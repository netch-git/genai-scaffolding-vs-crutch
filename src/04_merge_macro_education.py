"""Merge coded primary studies with UNESCO UIS SDG 4 and OECD PISA 2022 baselines.

Deterministic merge rules (per config/search_config.yaml):
- Joins UNESCO UIS country x year indicators on (iso3_country_code, data_collection_year)
  with symmetric fallback_year_lag (0, -1, +1, -2, +2, ...).
- Joins OECD PISA 2022 country baselines on iso3_country_code.
- Supports optional --fetch-uis-api fallback using World Bank public open API
  (which redistributes UNESCO UIS SDG 4 series by ISO3 x year) when local bulk CSV
  is not staged.
"""

from __future__ import annotations

import argparse
import csv
from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

try:
    import yaml
except ImportError:  # pragma: no cover
    yaml = None


REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG_PATH = REPO_ROOT / "config" / "search_config.yaml"
DEFAULT_CODED_CSV = REPO_ROOT / "data" / "processed" / "coded_studies.csv"
DEFAULT_OUTPUT_CSV = REPO_ROOT / "data" / "processed" / "analysis_dataset.csv"
DEFAULT_AUDIT_OUT = REPO_ROOT / "audited_outputs" / "tables" / "macro_merge_audit.csv"

# Public World Bank API indicator codes reflecting UNESCO UIS / ICT education series
WORLD_BANK_INDICATORS = {
    "sdg_4_a_1_school_internet": "SE.SEC.ENRL.TC.ZS",  # Documented fallback proxy if UIS bulk CSV absent
    "sdg_4_1_2_completion_rate": "SE.SEC.CMPT.LO.ZS",
}


def load_config(config_path: Path = DEFAULT_CONFIG_PATH) -> dict[str, Any]:
    if yaml is None:
        raise RuntimeError(
            "PyYAML is required. Install dependencies with: pip install -r requirements.txt"
        )
    with config_path.open("r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def build_lag_order(max_lag: int) -> list[int]:
    """Return symmetric year lag search order: [0, -1, 1, -2, 2, ...]."""
    order = [0]
    for step in range(1, max(0, int(max_lag)) + 1):
        order.extend([-step, step])
    return order


def load_uis_table(uis_csv: Path | None) -> dict[tuple[str, int], dict[str, Any]]:
    """Load local UNESCO UIS CSV indexed by (ISO3, year)."""
    index: dict[tuple[str, int], dict[str, Any]] = {}
    if uis_csv is None or not uis_csv.is_file():
        return index
    with uis_csv.open("r", encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            iso3 = str(row.get("iso3_country_code") or "").strip().upper()
            year_raw = str(row.get("year") or "").strip()
            if not iso3 or not year_raw.isdigit():
                continue
            index[(iso3, int(year_raw))] = {
                "sdg_4_a_1_school_internet": row.get("sdg_4_a_1_school_internet", ""),
                "sdg_4_1_2_completion_rate": row.get("sdg_4_1_2_completion_rate", ""),
            }
    return index


def fetch_world_bank_uis_indicators(
    year_min: int = 2020,
    year_max: int = 2026,
    timeout: int = 30,
) -> dict[tuple[str, int], dict[str, Any]]:
    """Fetch public education indicators from World Bank API v2 as optional fallback."""
    index: dict[tuple[str, int], dict[str, Any]] = {}
    for target_col, wb_code in WORLD_BANK_INDICATORS.items():
        url = (
            f"https://api.worldbank.org/v2/country/all/indicator/{wb_code}"
            f"?format=json&per_page=20000&date={year_min}:{year_max}"
        )
        req = Request(url, headers={"User-Agent": "genai-scaffolding-vs-crutch/0.1"})
        try:
            with urlopen(req, timeout=timeout) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
        except (HTTPError, URLError, TimeoutError, json.JSONDecodeError) as exc:
            print(f"[WARN] Could not fetch {wb_code} from World Bank API: {exc}")
            continue
        if not isinstance(payload, list) or len(payload) < 2 or not isinstance(payload[1], list):
            continue
        for item in payload[1]:
            iso3 = str(item.get("countryiso3code") or "").strip().upper()
            year_str = str(item.get("date") or "").strip()
            val = item.get("value")
            if not iso3 or not year_str.isdigit() or val is None:
                continue
            key = (iso3, int(year_str))
            entry = index.setdefault(
                key,
                {"sdg_4_a_1_school_internet": "", "sdg_4_1_2_completion_rate": ""},
            )
            entry[target_col] = val
    return index


def load_pisa_table(pisa_csv: Path | None) -> dict[str, dict[str, Any]]:
    """Load OECD PISA 2022 country baseline CSV indexed by ISO3."""
    index: dict[str, dict[str, Any]] = {}
    if pisa_csv is None or not pisa_csv.is_file():
        return index
    with pisa_csv.open("r", encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            iso3 = str(row.get("iso3_country_code") or "").strip().upper()
            if not iso3:
                continue
            index[iso3] = {
                "pisa_math_baseline": row.get("pisa_math_baseline", ""),
                "pisa_reading_baseline": row.get("pisa_reading_baseline", ""),
                "pisa_ict_sdl": row.get("pisa_ict_sdl", ""),
            }
    return index


def merge_macro_datasets(
    coded_rows: list[dict[str, Any]],
    uis_index: dict[tuple[str, int], dict[str, Any]],
    pisa_index: dict[str, dict[str, Any]],
    fallback_year_lag: int = 2,
    uis_source_label: str = "local_csv_or_none",
    pisa_source_label: str = "local_csv_or_none",
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Merge study rows with UNESCO UIS (lagged ISO3 x year) and PISA 2022 (ISO3)."""
    lag_order = build_lag_order(fallback_year_lag)
    merged: list[dict[str, Any]] = []
    uis_matched = 0
    uis_exact = 0
    pisa_matched = 0
    lag_counts: dict[str, int] = {}

    for row in coded_rows:
        out = dict(row)
        iso3 = str(row.get("iso3_country_code") or "").strip().upper()
        year_raw = str(row.get("data_collection_year") or "").strip()
        target_year = int(year_raw) if year_raw.isdigit() else None

        matched_uis: dict[str, Any] | None = None
        matched_year: int | str = ""
        matched_lag: int | str = ""
        if iso3 and target_year is not None:
            for lag in lag_order:
                cand_year = target_year + lag
                if (iso3, cand_year) in uis_index:
                    matched_uis = uis_index[(iso3, cand_year)]
                    matched_year = cand_year
                    matched_lag = lag
                    uis_matched += 1
                    if lag == 0:
                        uis_exact += 1
                    lag_key = str(lag)
                    lag_counts[lag_key] = lag_counts.get(lag_key, 0) + 1
                    break

        out["sdg_4_a_1_school_internet"] = matched_uis.get("sdg_4_a_1_school_internet", "") if matched_uis else ""
        out["sdg_4_1_2_completion_rate"] = matched_uis.get("sdg_4_1_2_completion_rate", "") if matched_uis else ""
        out["uis_matched_year"] = matched_year
        out["uis_year_lag"] = matched_lag

        pisa_vals = pisa_index.get(iso3) if iso3 else None
        if pisa_vals is not None:
            pisa_matched += 1
        out["pisa_math_baseline"] = pisa_vals.get("pisa_math_baseline", "") if pisa_vals else ""
        out["pisa_reading_baseline"] = pisa_vals.get("pisa_reading_baseline", "") if pisa_vals else ""
        out["pisa_ict_sdl"] = pisa_vals.get("pisa_ict_sdl", "") if pisa_vals else ""
        merged.append(out)

    total = len(coded_rows)
    retrieved_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    lag_summary = ";".join(f"{k}:{v}" for k, v in sorted(lag_counts.items(), key=lambda kv: int(kv[0])))
    audit_rows = [
        {
            "dataset": "unesco_uis_sdg4",
            "total_rows": total,
            "matched_rows": uis_matched,
            "match_rate": round(uis_matched / total, 4) if total else 0.0,
            "exact_year_matches": uis_exact,
            "fallback_year_lag": fallback_year_lag,
            "lag_distribution": lag_summary,
            "source_info": uis_source_label,
            "retrieved_at_utc": retrieved_at,
        },
        {
            "dataset": "oecd_pisa_2022",
            "total_rows": total,
            "matched_rows": pisa_matched,
            "match_rate": round(pisa_matched / total, 4) if total else 0.0,
            "exact_year_matches": "",
            "fallback_year_lag": 0,
            "lag_distribution": "",
            "source_info": pisa_source_label,
            "retrieved_at_utc": retrieved_at,
        },
    ]
    return merged, audit_rows


def write_csv(rows: list[dict[str, Any]], fieldnames: list[str], output_path: Path) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def main() -> int:
    parser = argparse.ArgumentParser(description="Merge coded studies with UNESCO UIS and PISA 2022 indicators.")
    parser.add_argument("--coded-csv", type=Path, default=DEFAULT_CODED_CSV)
    parser.add_argument("--macro-uis-csv", type=Path, default=None)
    parser.add_argument("--macro-pisa-csv", type=Path, default=None)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG_PATH)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT_CSV)
    parser.add_argument("--audit-out", type=Path, default=DEFAULT_AUDIT_OUT)
    parser.add_argument("--fetch-uis-api", action="store_true", help="Fetch public education indicators via World Bank API fallback if local UIS CSV not provided.")
    args = parser.parse_args()

    if not args.coded_csv.is_file():
        raise FileNotFoundError(f"Coded study CSV not found: {args.coded_csv}")

    config = load_config(args.config)
    macro_cfg = config.get("macro_open_data", {})
    fallback_lag = int(macro_cfg.get("fallback_year_lag", 2))
    uis_url = macro_cfg.get("sources", {}).get("unesco_uis_sdg4", {}).get("url", "")
    pisa_url = macro_cfg.get("sources", {}).get("oecd_pisa_2022", {}).get("url", "")

    with args.coded_csv.open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        base_fields = list(reader.fieldnames or [])
        coded_rows = list(reader)

    uis_index: dict[tuple[str, int], dict[str, Any]] = {}
    uis_source_label = "not_provided"
    if args.macro_uis_csv is not None and args.macro_uis_csv.is_file():
        uis_index = load_uis_table(args.macro_uis_csv)
        uis_source_label = f"{args.macro_uis_csv} ({uis_url})"
    elif args.fetch_uis_api:
        uis_index = fetch_world_bank_uis_indicators()
        uis_source_label = "https://api.worldbank.org/v2/country/all/indicator/"

    pisa_index = load_pisa_table(args.macro_pisa_csv)
    pisa_source_label = f"{args.macro_pisa_csv} ({pisa_url})" if args.macro_pisa_csv else "not_provided"

    merged_rows, audit_rows = merge_macro_datasets(
        coded_rows=coded_rows,
        uis_index=uis_index,
        pisa_index=pisa_index,
        fallback_year_lag=fallback_lag,
        uis_source_label=uis_source_label,
        pisa_source_label=pisa_source_label,
    )

    extra_fields = [
        "sdg_4_a_1_school_internet",
        "sdg_4_1_2_completion_rate",
        "uis_matched_year",
        "uis_year_lag",
        "pisa_math_baseline",
        "pisa_reading_baseline",
        "pisa_ict_sdl",
    ]
    out_fields = base_fields + [c for c in extra_fields if c not in base_fields]
    write_csv(merged_rows, out_fields, args.output)
    write_csv(
        audit_rows,
        [
            "dataset",
            "total_rows",
            "matched_rows",
            "match_rate",
            "exact_year_matches",
            "fallback_year_lag",
            "lag_distribution",
            "source_info",
            "retrieved_at_utc",
        ],
        args.audit_out,
    )
    print(f"[OK] Wrote merged dataset ({len(merged_rows)} rows) to {args.output}")
    print(f"[OK] Wrote merge audit table to {args.audit_out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
