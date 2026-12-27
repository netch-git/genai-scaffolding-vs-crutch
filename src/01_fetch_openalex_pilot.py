"""Fetch candidate studies from OpenAlex API using config/search_config.yaml.

Complies with GEMINI.md:
- Reads parameters from config/search_config.yaml (no hardcoded search ranges).
- Uses https://api.openalex.org/works with structured filter= and minimal select=.
- Reads OPENALEX_API_KEY from environment (.env or Colab Secrets), never hardcoded.
- Defaults to pilot mode (small sample) before full retrieval.
"""

from __future__ import annotations

import argparse
import csv
from datetime import datetime, timezone
import json
import os
from pathlib import Path
from typing import Any
from urllib.parse import urlencode
from urllib.request import Request, urlopen

try:
    import yaml
except ImportError:  # pragma: no cover - fallback message in CLI
    yaml = None


REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG_PATH = REPO_ROOT / "config" / "search_config.yaml"
DEFAULT_OUTPUT_DIR = REPO_ROOT / "data" / "raw"

OPENALEX_ENDPOINT = "https://api.openalex.org/works"
OPENALEX_SELECT = ",".join(
    [
        "id",
        "doi",
        "title",
        "publication_year",
        "publication_date",
        "type",
        "is_retracted",
        "cited_by_count",
        "primary_location",
        "authorships",
        "open_access",
        "abstract_inverted_index",
    ]
)


def load_config(config_path: Path = DEFAULT_CONFIG_PATH) -> dict[str, Any]:
    """Load YAML configuration file."""
    if yaml is None:
        raise RuntimeError(
            "PyYAML is required. Install dependencies with: pip install -r requirements.txt"
        )
    with config_path.open("r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def _or_clause(terms: list[str]) -> str:
    """Build a parenthesized OR expression for OpenAlex search filters."""
    cleaned = [t.replace("*", "").strip() for t in terms if t and t.strip()]
    if not cleaned:
        return ""
    return "(" + " OR ".join(f'"{t}"' for t in cleaned) + ")"


def build_openalex_params(
    config: dict[str, Any],
    mode: str | None = None,
    per_page: int = 20,
    page: int = 1,
) -> dict[str, str]:
    """Build structured OpenAlex query parameters from config."""
    project_cfg = config.get("project", {})
    search_cfg = config.get("literature_search", {})
    active_mode = mode or project_cfg.get("mode", "pilot")

    year_min = int(search_cfg.get("publication_year_min", 2022))
    month_min = int(search_cfg.get("publication_month_min", 11))
    year_max = int(search_cfg.get("publication_year_max", 2026))
    from_date = f"{year_min:04d}-{month_min:02d}-01"
    to_date = f"{year_max:04d}-12-31"

    # Combine all four PICOS-aligned query groups from config/search_config.yaml
    query_terms = search_cfg.get("query_terms", {})
    clauses = [
        _or_clause(query_terms.get("intervention", [])),
        _or_clause(query_terms.get("outcome", [])),
        _or_clause(query_terms.get("mechanism_context", [])),
        _or_clause(query_terms.get("design", [])),
    ]
    combined_query = " AND ".join(c for c in clauses if c)

    filters = [
        f"from_publication_date:{from_date}",
        f"to_publication_date:{to_date}",
        "type:article",
    ]
    if combined_query:
        filters.append(f"title_and_abstract.search:{combined_query}")

    effective_per_page = min(per_page, 25) if active_mode == "pilot" else min(per_page, 200)
    params: dict[str, str] = {
        "filter": ",".join(filters),
        "select": OPENALEX_SELECT,
        "sort": "cited_by_count:desc",
        "per-page": str(effective_per_page),
        "page": str(page),
    }

    api_key = os.environ.get("OPENALEX_API_KEY", "").strip()
    if api_key:
        params["api_key"] = api_key

    mailto = os.environ.get("CROSSREF_MAILTO", "").strip()
    if mailto:
        params["mailto"] = mailto

    return params


def reconstruct_abstract(
    inverted_index: dict[str, list[int]] | None,
    max_chars: int = 2000,
) -> str:
    """Reconstruct plain-text abstract from OpenAlex abstract_inverted_index."""
    if not inverted_index or not isinstance(inverted_index, dict):
        return ""
    positions: dict[int, str] = {}
    for token, idxs in inverted_index.items():
        if not isinstance(idxs, list):
            continue
        for pos in idxs:
            if isinstance(pos, int):
                positions[pos] = str(token)
    if not positions:
        return ""
    text = " ".join(positions[i] for i in sorted(positions))
    text = " ".join(text.split())
    if max_chars > 0 and len(text) > max_chars:
        return text[:max_chars].rstrip()
    return text


def normalize_work_row(work: dict[str, Any]) -> dict[str, Any]:
    """Flatten one OpenAlex work JSON record into a CSV row."""
    doi_raw = work.get("doi") or ""
    doi = doi_raw.replace("https://doi.org/", "").replace("http://doi.org/", "").strip()

    authorships = work.get("authorships") or []
    first_author = ""
    countries: list[str] = []
    if authorships:
        first_author = (authorships[0].get("author") or {}).get("display_name", "")
        for authorship in authorships:
            for c in authorship.get("countries") or []:
                if c and c not in countries:
                    countries.append(c)

    primary_location = work.get("primary_location") or {}
    source = primary_location.get("source") or {}
    open_access = work.get("open_access") or {}

    return {
        "openalex_id": work.get("id", ""),
        "doi": doi,
        "title": work.get("title", ""),
        "first_author": first_author,
        "author_countries": ";".join(countries),
        "publication_year": work.get("publication_year", ""),
        "publication_date": work.get("publication_date", ""),
        "journal_source": source.get("display_name", ""),
        "type": work.get("type", ""),
        "is_retracted": bool(work.get("is_retracted", False)),
        "cited_by_count": work.get("cited_by_count", 0),
        "oa_url": open_access.get("oa_url") or "",
        "abstract": reconstruct_abstract(work.get("abstract_inverted_index")),
    }


def fetch_page(params: dict[str, str], timeout: int = 30) -> dict[str, Any]:
    """Fetch a single JSON page from OpenAlex API."""
    query = urlencode(params)
    url = f"{OPENALEX_ENDPOINT}?{query}"
    req = Request(
        url,
        headers={"User-Agent": "genai-scaffolding-vs-crutch/0.1 (academic-research)"},
    )
    with urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def save_rows_csv(rows: list[dict[str, Any]], output_path: Path) -> None:
    """Write normalized rows to CSV."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = [
        "openalex_id",
        "doi",
        "title",
        "first_author",
        "author_countries",
        "publication_year",
        "publication_date",
        "journal_source",
        "type",
        "is_retracted",
        "cited_by_count",
        "oa_url",
        "abstract",
    ]
    with output_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)


def main() -> int:
    parser = argparse.ArgumentParser(description="Fetch OpenAlex records for screening.")
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG_PATH)
    parser.add_argument("--mode", choices=["pilot", "full"], default=None)
    parser.add_argument("--per-page", type=int, default=20)
    parser.add_argument("--max-pages", type=int, default=1)
    parser.add_argument("--output", type=Path, default=None)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    config = load_config(args.config)
    active_mode = args.mode or config.get("project", {}).get("mode", "pilot")
    max_pages = 1 if active_mode == "pilot" else max(1, args.max_pages)

    sample_params = build_openalex_params(config, mode=active_mode, per_page=args.per_page, page=1)
    redacted_params = {k: ("***" if k == "api_key" else v) for k, v in sample_params.items()}
    print(f"[INFO] Mode: {active_mode} | max_pages: {max_pages}")
    print(f"[INFO] Endpoint: {OPENALEX_ENDPOINT}")
    print(f"[INFO] Params: {json.dumps(redacted_params, ensure_ascii=False)}")

    if args.dry_run:
        print("[INFO] Dry run enabled; no HTTP request sent.")
        return 0

    all_rows: list[dict[str, Any]] = []
    for page in range(1, max_pages + 1):
        params = build_openalex_params(config, mode=active_mode, per_page=args.per_page, page=page)
        payload = fetch_page(params)
        results = payload.get("results") or []
        if not results:
            break
        for work in results:
            all_rows.append(normalize_work_row(work))
        meta = payload.get("meta") or {}
        print(
            f"[INFO] Page {page}: fetched {len(results)} works (total count reported: {meta.get('count', 'unknown')})"
        )

    date_tag = datetime.now(timezone.utc).strftime("%Y%m%d")
    output_path = args.output or (DEFAULT_OUTPUT_DIR / f"openalex_{active_mode}_{date_tag}.csv")
    save_rows_csv(all_rows, output_path)
    print(f"[OK] Wrote {len(all_rows)} rows to {output_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
