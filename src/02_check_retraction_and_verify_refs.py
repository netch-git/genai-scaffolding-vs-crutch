"""Verify DOI existence and retraction/correction status via Crossref and OpenAlex.

Outputs an audited CSV table under audited_outputs/tables/doi_retraction_audit.csv
without fabricating any bibliographic metadata.
"""

from __future__ import annotations

import argparse
import csv
from datetime import datetime, timezone
import json
import os
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen


REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUTPUT = REPO_ROOT / "audited_outputs" / "tables" / "doi_retraction_audit.csv"

# Seed DOIs explicitly cited in protocol/proposal.md (including known retracted check case)
PROPOSAL_SEED_DOIS = [
    "10.1073/pnas.2422633122",
    "10.3389/feduc.2026.1971476",
    "10.59657/2993-0227.brs.26.041",
    "10.1057/s41599-025-04787-y",
]


def clean_doi(raw: str) -> str:
    """Normalize a DOI string by stripping URL prefixes and whitespace."""
    doi = raw.strip()
    for prefix in ("https://doi.org/", "http://doi.org/", "doi:", "DOI:"):
        if doi.lower().startswith(prefix.lower()):
            doi = doi[len(prefix) :].strip()
    return doi


def fetch_json(url: str, timeout: int = 20) -> dict[str, Any]:
    """Perform a GET request and parse JSON response."""
    mailto = os.environ.get("CROSSREF_MAILTO", "").strip()
    ua = "genai-scaffolding-vs-crutch/0.1 (retraction-audit)"
    if mailto:
        ua += f" mailto:{mailto}"
    req = Request(url, headers={"User-Agent": ua})
    with urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def audit_single_doi(doi: str) -> dict[str, Any]:
    """Check one DOI against Crossref and OpenAlex for existence and updates."""
    norm = clean_doi(doi)
    checked_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    result: dict[str, Any] = {
        "doi": norm,
        "crossref_found": False,
        "crossref_title": "",
        "crossref_year": "",
        "crossref_update_types": "",
        "openalex_found": False,
        "openalex_is_retracted": "",
        "retraction_flag": "unknown",
        "checked_at_utc": checked_at,
        "error": "",
    }

    errors: list[str] = []

    # Crossref check
    try:
        cr_url = f"https://api.crossref.org/works/{quote(norm, safe='')}"
        cr_data = fetch_json(cr_url).get("message", {})
        result["crossref_found"] = True
        titles = cr_data.get("title") or []
        result["crossref_title"] = titles[0] if titles else ""
        date_parts = (
            (cr_data.get("published-print") or {}).get("date-parts")
            or (cr_data.get("published-online") or {}).get("date-parts")
            or (cr_data.get("issued") or {}).get("date-parts")
            or [[]]
        )
        if date_parts and date_parts[0]:
            result["crossref_year"] = date_parts[0][0]
        updates = cr_data.get("update-to") or []
        update_types = sorted({str(u.get("type", "")).lower() for u in updates if u.get("type")})
        result["crossref_update_types"] = ";".join(update_types)
    except (HTTPError, URLError, TimeoutError, json.JSONDecodeError) as exc:
        errors.append(f"crossref:{exc}")

    # OpenAlex check
    try:
        oa_url = (
            f"https://api.openalex.org/works/https://doi.org/{quote(norm, safe='')}"
            "?select=id,doi,is_retracted"
        )
        api_key = os.environ.get("OPENALEX_API_KEY", "").strip()
        if api_key:
            oa_url += f"&api_key={quote(api_key, safe='')}"
        oa_data = fetch_json(oa_url)
        result["openalex_found"] = True
        result["openalex_is_retracted"] = bool(oa_data.get("is_retracted", False))
    except (HTTPError, URLError, TimeoutError, json.JSONDecodeError) as exc:
        errors.append(f"openalex:{exc}")

    update_text = result["crossref_update_types"]
    if result["openalex_is_retracted"] is True or "retraction" in update_text:
        result["retraction_flag"] = "retracted"
    elif "correction" in update_text or "erratum" in update_text or "corrigendum" in update_text:
        result["retraction_flag"] = "corrected"
    elif result["crossref_found"] or result["openalex_found"]:
        result["retraction_flag"] = "clean"

    result["error"] = " | ".join(errors)
    return result


def load_dois_from_csv(csv_path: Path, doi_column: str = "doi") -> list[str]:
    """Read unique non-empty DOIs from a CSV file."""
    dois: list[str] = []
    seen: set[str] = set()
    with csv_path.open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            raw = (row.get(doi_column) or "").strip()
            if not raw:
                continue
            norm = clean_doi(raw)
            if norm and norm not in seen:
                seen.add(norm)
                dois.append(norm)
    return dois


def write_audit_csv(rows: list[dict[str, Any]], output_path: Path) -> None:
    """Write retraction audit results to CSV."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = [
        "doi",
        "crossref_found",
        "crossref_title",
        "crossref_year",
        "crossref_update_types",
        "openalex_found",
        "openalex_is_retracted",
        "retraction_flag",
        "checked_at_utc",
        "error",
    ]
    with output_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def main() -> int:
    parser = argparse.ArgumentParser(description="Verify DOIs and audit retraction status.")
    parser.add_argument("--input-csv", type=Path, default=None, help="CSV file containing a doi column.")
    parser.add_argument("--doi-column", default="doi")
    parser.add_argument("--dois", nargs="*", default=None, help="Explicit DOI list to check.")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--seed-proposal", action="store_true", help="Audit seed DOIs from protocol/proposal.md.")
    args = parser.parse_args()

    target_dois: list[str] = []
    if args.seed_proposal:
        target_dois.extend(PROPOSAL_SEED_DOIS)
    if args.input_csv is not None:
        target_dois.extend(load_dois_from_csv(args.input_csv, doi_column=args.doi_column))
    if args.dois:
        target_dois.extend(args.dois)

    if not target_dois:
        parser.error("Provide --seed-proposal, --input-csv, or --dois.")

    unique_dois = list(dict.fromkeys(clean_doi(d) for d in target_dois if clean_doi(d)))
    print(f"[INFO] Auditing {len(unique_dois)} DOI(s)...")

    rows = []
    for idx, doi in enumerate(unique_dois, start=1):
        row = audit_single_doi(doi)
        rows.append(row)
        print(f"  [{idx}/{len(unique_dois)}] {doi} -> {row['retraction_flag']}")

    write_audit_csv(rows, args.output)
    print(f"[OK] Wrote audit table to {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
