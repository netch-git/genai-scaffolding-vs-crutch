"""Deduplicate OpenAlex records, exclude retracted papers, and run PICOS screening.

Outputs:
- audited_outputs/tables/prisma_flow_counts.csv
- data/processed/screening_candidates.csv (pre-filled with protocol/coding_schema.csv columns)
"""

from __future__ import annotations

import argparse
import csv
from pathlib import Path
import re
from typing import Any

try:
    import yaml
except ImportError:  # pragma: no cover
    yaml = None


REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG_PATH = REPO_ROOT / "config" / "search_config.yaml"
DEFAULT_SCHEMA_PATH = REPO_ROOT / "protocol" / "coding_schema.csv"
DEFAULT_PRISMA_OUT = REPO_ROOT / "audited_outputs" / "tables" / "prisma_flow_counts.csv"
DEFAULT_CANDIDATES_OUT = REPO_ROOT / "data" / "processed" / "screening_candidates.csv"


def load_config(config_path: Path = DEFAULT_CONFIG_PATH) -> dict[str, Any]:
    if yaml is None:
        raise RuntimeError(
            "PyYAML is required. Install dependencies with: pip install -r requirements.txt"
        )
    with config_path.open("r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def clean_doi(raw: str) -> str:
    doi = str(raw or "").strip().lower()
    for prefix in ("https://doi.org/", "http://doi.org/", "doi:"):
        if doi.startswith(prefix):
            doi = doi[len(prefix) :].strip()
    return doi


def _normalize_title(raw: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9\s]", " ", str(raw or "").lower())).strip()


def _parse_bool(val: Any) -> bool:
    return str(val or "").strip().lower() in ("true", "1", "yes")


def _extract_surname(full_name: str) -> str:
    tokens = [t for t in re.split(r"[\s,]+", str(full_name or "").strip()) if t]
    if not tokens:
        return "anon"
    raw = tokens[-1] if "," not in str(full_name or "") else tokens[0]
    cleaned = re.sub(r"[^a-z0-9]", "", raw.lower())
    return cleaned or "anon"


def _make_study_id(first_author: str, pub_year: str, used_ids: dict[str, int]) -> str:
    base = f"{_extract_surname(first_author)}_{pub_year or 'nd'}"
    count = used_ids.get(base, 0)
    used_ids[base] = count + 1
    return base if count == 0 else f"{base}_{count + 1}"


def _matches_any_term(text_lower: str, terms: list[str]) -> bool:
    for term in terms:
        cleaned = term.replace("*", "").strip().lower()
        if not cleaned:
            continue
        if cleaned in text_lower:
            return True
    return False


def load_retraction_map(retraction_csv: Path | None) -> dict[str, str]:
    """Load DOI -> retraction_flag mapping from audited retraction CSV."""
    if retraction_csv is None or not retraction_csv.is_file():
        return {}
    mapping: dict[str, str] = {}
    with retraction_csv.open("r", encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            doi = clean_doi(row.get("doi", ""))
            if doi:
                mapping[doi] = str(row.get("retraction_flag") or "unknown").strip().lower()
    return mapping


def load_schema_columns(schema_path: Path = DEFAULT_SCHEMA_PATH) -> list[str]:
    with schema_path.open("r", encoding="utf-8", newline="") as f:
        return [row["column_name"] for row in csv.DictReader(f)]


def screen_records(
    raw_rows: list[dict[str, Any]],
    config: dict[str, Any],
    retraction_map: dict[str, str] | None = None,
    schema_columns: list[str] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Deduplicate, exclude retracted studies, apply PICOS keyword screening."""
    rmap = retraction_map or {}
    coding_cols = schema_columns or load_schema_columns()
    query_terms = config.get("literature_search", {}).get("query_terms", {})

    intervention_terms = query_terms.get("intervention", [])
    outcome_terms = query_terms.get("outcome", [])
    design_terms = query_terms.get("design", [])

    identified = len(raw_rows)
    seen_keys: set[str] = set()
    unique_rows: list[dict[str, Any]] = []
    duplicates_removed = 0

    for row in raw_rows:
        doi = clean_doi(row.get("doi", ""))
        title_key = _normalize_title(row.get("title", ""))
        dedup_key = f"doi:{doi}" if doi else f"title:{title_key}"
        if not dedup_key or dedup_key in ("doi:", "title:"):
            duplicates_removed += 1
            continue
        if dedup_key in seen_keys:
            duplicates_removed += 1
            continue
        seen_keys.add(dedup_key)
        unique_rows.append(row)

    records_screened = len(unique_rows)
    retracted_excluded = 0
    title_abstract_excluded = 0
    full_text_candidates = 0

    used_study_ids: dict[str, int] = {}
    candidates: list[dict[str, Any]] = []

    for row in unique_rows:
        doi = clean_doi(row.get("doi", ""))
        oa_retracted = _parse_bool(row.get("is_retracted", False))
        audit_flag = rmap.get(doi, "retracted" if oa_retracted else "clean")
        if oa_retracted or audit_flag == "retracted":
            retracted_excluded += 1
            continue

        title = str(row.get("title") or "")
        abstract = str(row.get("abstract") or "")
        text_lower = f"{title} {abstract}".lower()

        has_intervention = _matches_any_term(text_lower, intervention_terms) if intervention_terms else True
        has_outcome = _matches_any_term(text_lower, outcome_terms) if outcome_terms else True
        has_design = _matches_any_term(text_lower, design_terms) if design_terms else True

        # Check title/abstract; if abstract is missing, avoid aggressive false-negative drop
        reasons: list[str] = []
        if not has_intervention:
            reasons.append("no_genai_intervention_term")
        if abstract.strip():
            if not has_outcome:
                reasons.append("no_outcome_term")
            if not has_design:
                reasons.append("no_experimental_design_term")

        if reasons:
            screen_status = "exclude_title_abstract"
            exclusion_reason = ";".join(reasons)
            title_abstract_excluded += 1
        else:
            screen_status = "include_full_text_review"
            exclusion_reason = ""
            full_text_candidates += 1

        pub_date = str(row.get("publication_date") or "")
        pub_year = str(row.get("publication_year") or (pub_date[:4] if len(pub_date) >= 4 else ""))
        pub_month = pub_date[5:7] if len(pub_date) >= 7 and pub_date[5:7].isdigit() else ""
        first_author = str(row.get("first_author") or "")

        out_row: dict[str, Any] = {col: "" for col in coding_cols}
        out_row.update(
            {
                "study_id": _make_study_id(first_author, pub_year, used_study_ids),
                "doi": doi,
                "first_author": first_author,
                "pub_year": pub_year,
                "pub_month": int(pub_month) if pub_month else "",
                "retraction_status": audit_flag if audit_flag in ("clean", "corrected", "expression_of_concern", "retracted") else "clean",
                "coding_pass": "pass1",
                "oa_url": str(row.get("oa_url") or ""),
                "title": title,
                "journal_source": str(row.get("journal_source") or ""),
                "author_countries": str(row.get("author_countries") or ""),
                "screen_status": screen_status,
                "exclusion_reason": exclusion_reason,
            }
        )
        candidates.append(out_row)

    prisma_rows = [
        {"stage": "identified", "count": identified, "notes": "Records identified via OpenAlex API"},
        {"stage": "duplicates_removed", "count": duplicates_removed, "notes": "Deduplicated by normalized DOI or title"},
        {"stage": "records_screened", "count": records_screened, "notes": "Unique records screened"},
        {"stage": "retracted_excluded", "count": retracted_excluded, "notes": "Excluded due to retraction flag (OpenAlex/Crossref)"},
        {"stage": "title_abstract_excluded", "count": title_abstract_excluded, "notes": "Excluded at title/abstract PICOS keyword screen"},
        {"stage": "full_text_candidates", "count": full_text_candidates, "notes": "Retained for full-text eligibility & effect-size coding"},
    ]
    return prisma_rows, candidates


def write_csv(rows: list[dict[str, Any]], fieldnames: list[str], output_path: Path) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def main() -> int:
    parser = argparse.ArgumentParser(description="Screen OpenAlex records and generate PRISMA flow counts.")
    parser.add_argument("--raw-csv", type=Path, required=True, help="Raw OpenAlex CSV from step 01.")
    parser.add_argument("--retraction-csv", type=Path, default=None, help="Optional DOI retraction audit CSV from step 02.")
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG_PATH)
    parser.add_argument("--prisma-out", type=Path, default=DEFAULT_PRISMA_OUT)
    parser.add_argument("--candidates-out", type=Path, default=DEFAULT_CANDIDATES_OUT)
    args = parser.parse_args()

    config = load_config(args.config)
    schema_cols = load_schema_columns(DEFAULT_SCHEMA_PATH)
    retraction_map = load_retraction_map(args.retraction_csv)

    with args.raw_csv.open("r", encoding="utf-8", newline="") as f:
        raw_rows = list(csv.DictReader(f))

    prisma_rows, candidates = screen_records(
        raw_rows=raw_rows,
        config=config,
        retraction_map=retraction_map,
        schema_columns=schema_cols,
    )

    write_csv(prisma_rows, ["stage", "count", "notes"], args.prisma_out)
    extra_cols = ["oa_url", "title", "journal_source", "author_countries", "screen_status", "exclusion_reason"]
    candidate_cols = schema_cols + [c for c in extra_cols if c not in schema_cols]
    write_csv(candidates, candidate_cols, args.candidates_out)

    print(f"[OK] Wrote PRISMA flow counts to {args.prisma_out}")
    for row in prisma_rows:
        print(f"  - {row['stage']}: {row['count']}")
    print(f"[OK] Wrote {len(candidates)} screening record(s) to {args.candidates_out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
