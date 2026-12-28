"""Fetch supplementary candidate studies from Crossref, PubMed/PMC, and arXiv.

Merges with an existing OpenAlex CSV (e.g., data/raw/openalex_pilot_20261227.csv)
to produce a multi-database PRISMA 2020 raw identification corpus under data/raw/.
"""

from __future__ import annotations

import argparse
import csv
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
import xml.etree.ElementTree as ET


REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUTPUT = REPO_ROOT / "data" / "raw" / "combined_search_20261227.csv"

FIELDNAMES = [
    "source_db",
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


def _clean_doi(raw: str) -> str:
    doi = str(raw or "").strip().lower()
    for prefix in ("https://doi.org/", "http://doi.org/", "doi:"):
        if doi.startswith(prefix):
            doi = doi[len(prefix) :].strip()
    return doi


def _strip_tags(raw: str) -> str:
    return " ".join(re.sub(r"<[^>]+>", " ", str(raw or "")).split())


def _http_get(url: str, timeout: int = 25) -> bytes:
    mailto = os.environ.get("CROSSREF_MAILTO", "ky.netch@gmail.com").strip()
    ua = f"genai-scaffolding-vs-crutch/0.2 (mailto:{mailto})"
    req = Request(url, headers={"User-Agent": ua})
    with urlopen(req, timeout=timeout) as resp:
        return resp.read()


def fetch_crossref_records(queries: list[str], rows_per_query: int = 35) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for q in queries:
        params = urlencode(
            {
                "query.bibliographic": q,
                "filter": "from-pub-date:2022-11-01,until-pub-date:2026-12-31,type:journal-article",
                "rows": str(rows_per_query),
                "select": "DOI,title,author,published,published-print,published-online,issued,container-title,abstract,is-referenced-by-count,update-to,link",
            }
        )
        url = f"https://api.crossref.org/works?{params}"
        try:
            payload = json.loads(_http_get(url).decode("utf-8"))
        except (HTTPError, URLError, TimeoutError, json.JSONDecodeError) as exc:
            print(f"[WARN] Crossref query failed ({q[:40]}...): {exc}")
            continue

        for item in payload.get("message", {}).get("items", []):
            titles = item.get("title") or []
            title = _strip_tags(titles[0]) if titles else ""
            if not title:
                continue
            authors = item.get("author") or []
            first_author = ""
            if authors:
                first_author = " ".join(
                    p for p in [str(authors[0].get("given") or "").strip(), str(authors[0].get("family") or "").strip()] if p
                )
            date_parts = (
                (item.get("published-print") or {}).get("date-parts")
                or (item.get("published-online") or {}).get("date-parts")
                or (item.get("published") or {}).get("date-parts")
                or (item.get("issued") or {}).get("date-parts")
                or [[]]
            )
            year = ""
            pub_date = ""
            if date_parts and date_parts[0]:
                parts = date_parts[0]
                year = str(parts[0])
                month = f"{int(parts[1]):02d}" if len(parts) >= 2 else "01"
                day = f"{int(parts[2]):02d}" if len(parts) >= 3 else "01"
                pub_date = f"{year}-{month}-{day}"
            containers = item.get("container-title") or []
            journal = str(containers[0]).strip() if containers else ""
            updates = item.get("update-to") or []
            is_ret = any("retraction" in str(u.get("type", "")).lower() for u in updates)
            oa_url = ""
            for lk in item.get("link") or []:
                if lk.get("URL"):
                    oa_url = str(lk["URL"])
                    break
            records.append(
                {
                    "source_db": "Crossref",
                    "openalex_id": "",
                    "doi": _clean_doi(item.get("DOI", "")),
                    "title": title,
                    "first_author": first_author,
                    "author_countries": "",
                    "publication_year": year,
                    "publication_date": pub_date,
                    "journal_source": journal,
                    "type": "article",
                    "is_retracted": is_ret,
                    "cited_by_count": item.get("is-referenced-by-count", 0),
                    "oa_url": oa_url,
                    "abstract": _strip_tags(item.get("abstract", ""))[:2000],
                }
            )
    return records


def fetch_pmc_records(term: str, retmax: int = 50) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    search_url = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi?" + urlencode(
        {
            "db": "pmc",
            "term": f'({term}) AND ("2022/11/01"[PDAT] : "2026/12/31"[PDAT])',
            "retmax": str(retmax),
            "retmode": "json",
            "sort": "relevance",
        }
    )
    try:
        sdata = json.loads(_http_get(search_url).decode("utf-8"))
        ids = sdata.get("esearchresult", {}).get("idlist", [])
    except (HTTPError, URLError, TimeoutError, json.JSONDecodeError) as exc:
        print(f"[WARN] PMC esearch failed: {exc}")
        return records

    if not ids:
        return records

    summary_url = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esummary.fcgi?" + urlencode(
        {"db": "pmc", "id": ",".join(ids), "retmode": "json"}
    )
    try:
        pdata = json.loads(_http_get(summary_url).decode("utf-8")).get("result", {})
    except (HTTPError, URLError, TimeoutError, json.JSONDecodeError) as exc:
        print(f"[WARN] PMC esummary failed: {exc}")
        return records

    for pmc_uid in ids:
        item = pdata.get(str(pmc_uid))
        if not isinstance(item, dict):
            continue
        title = _strip_tags(item.get("title", ""))
        if not title:
            continue
        doi = ""
        pmcid = f"PMC{pmc_uid}"
        for aid in item.get("articleids") or []:
            if aid.get("idtype") == "doi":
                doi = _clean_doi(aid.get("value", ""))
            elif aid.get("idtype") == "pmcid":
                pmcid = str(aid.get("value", pmcid))
        authors = item.get("authors") or []
        first_author = str(authors[0].get("name", "")) if authors else ""
        pub_date = str(item.get("epubdate") or item.get("pubdate") or "")
        year = pub_date[:4] if len(pub_date) >= 4 and pub_date[:4].isdigit() else ""
        records.append(
            {
                "source_db": "PubMed/PMC",
                "openalex_id": pmcid,
                "doi": doi,
                "title": title,
                "first_author": first_author,
                "author_countries": "",
                "publication_year": year,
                "publication_date": pub_date,
                "journal_source": str(item.get("fulljournalname") or item.get("source") or ""),
                "type": "article",
                "is_retracted": "retracted" in title.lower(),
                "cited_by_count": 0,
                "oa_url": f"https://pmc.ncbi.nlm.nih.gov/articles/{pmcid}/",
                "abstract": "",
            }
        )
    return records


def fetch_arxiv_records(query: str, max_results: int = 30) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    url = "https://export.arxiv.org/api/query?" + urlencode(
        {
            "search_query": query,
            "start": "0",
            "max_results": str(max_results),
            "sortBy": "relevance",
            "sortOrder": "descending",
        }
    )
    try:
        xml_bytes = _http_get(url)
        root = ET.fromstring(xml_bytes)
    except (HTTPError, URLError, TimeoutError, ET.ParseError) as exc:
        print(f"[WARN] arXiv query failed: {exc}")
        return records

    ns = {"atom": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom"}
    for entry in root.findall("atom:entry", ns):
        published = (entry.findtext("atom:published", "", ns) or "").strip()
        if not published or published < "2022-11-01":
            continue
        title = " ".join((entry.findtext("atom:title", "", ns) or "").split())
        abstract = " ".join((entry.findtext("atom:summary", "", ns) or "").split())[:2000]
        author_el = entry.find("atom:author/atom:name", ns)
        first_author = author_el.text.strip() if author_el is not None and author_el.text else ""
        doi_el = entry.find("arxiv:doi", ns)
        doi = _clean_doi(doi_el.text) if doi_el is not None and doi_el.text else ""
        entry_id = (entry.findtext("atom:id", "", ns) or "").strip()
        records.append(
            {
                "source_db": "arXiv",
                "openalex_id": entry_id,
                "doi": doi,
                "title": title,
                "first_author": first_author,
                "author_countries": "",
                "publication_year": published[:4],
                "publication_date": published[:10],
                "journal_source": "arXiv preprint",
                "type": "preprint",
                "is_retracted": False,
                "cited_by_count": 0,
                "oa_url": entry_id.replace("/abs/", "/pdf/"),
                "abstract": abstract,
            }
        )
    return records


def load_existing_csv(csv_path: Path, source_label: str = "OpenAlex") -> list[dict[str, Any]]:
    if not csv_path.is_file():
        return []
    rows: list[dict[str, Any]] = []
    with csv_path.open("r", encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            out = {k: r.get(k, "") for k in FIELDNAMES}
            out["source_db"] = r.get("source_db") or source_label
            rows.append(out)
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description="Fetch supplementary multi-database candidates.")
    parser.add_argument("--openalex-csv", type=Path, default=REPO_ROOT / "data" / "raw" / "openalex_pilot_20261227.csv")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--rows-per-crossref", type=int, default=35)
    parser.add_argument("--pmc-retmax", type=int, default=50)
    parser.add_argument("--arxiv-max", type=int, default=30)
    args = parser.parse_args()

    oa_rows = load_existing_csv(args.openalex_csv, "OpenAlex")
    print(f"[INFO] Loaded {len(oa_rows)} OpenAlex records from {args.openalex_csv}")

    cr_queries = [
        "generative AI guardrails learning unassisted exam RCT",
        "ChatGPT delayed post-test retention vocabulary control group",
        "AI tutor scaffolding quasi-experimental learning outcome",
        "LLM cognitive offloading learning performance experiment",
    ]
    cr_rows = fetch_crossref_records(cr_queries, rows_per_query=args.rows_per_crossref)
    print(f"[INFO] Fetched {len(cr_rows)} Crossref records")

    pmc_term = (
        '("generative AI"[Title/Abstract] OR "ChatGPT"[Title/Abstract] OR "AI tutor"[Title/Abstract] OR "large language model"[Title/Abstract]) '
        'AND ("retention"[Title/Abstract] OR "delayed"[Title/Abstract] OR "scaffolding"[Title/Abstract] OR "guardrail"[Title/Abstract] OR "unassisted"[Title/Abstract]) '
        'AND ("randomized"[Title/Abstract] OR "quasi-experimental"[Title/Abstract] OR "control group"[Title/Abstract])'
    )
    pmc_rows = fetch_pmc_records(pmc_term, retmax=args.pmc_retmax)
    print(f"[INFO] Fetched {len(pmc_rows)} PubMed/PMC records")

    arxiv_query = 'all:("AI tutor" OR "ChatGPT" OR "LLM") AND all:("guardrail" OR "scaffolding" OR "unassisted") AND all:("randomized" OR "RCT" OR "experiment") AND all:("learning")'
    arxiv_rows = fetch_arxiv_records(arxiv_query, max_results=args.arxiv_max)
    print(f"[INFO] Fetched {len(arxiv_rows)} arXiv records")

    all_rows = oa_rows + cr_rows + pmc_rows + arxiv_rows
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=FIELDNAMES)
        writer.writeheader()
        writer.writerows(all_rows)

    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    print(f"[OK] Wrote {len(all_rows)} combined raw records to {args.output} ({stamp})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
