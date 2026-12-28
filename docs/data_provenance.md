# Data Provenance and Merge Specifications

**Frozen Snapshot Date:** `2026-12-27`

## 1. Bibliographic Databases
- **OpenAlex API** (`https://api.openalex.org/works`): Initial structured 4-group PICOS pull retrieved via Google Colab (`data/raw/openalex_pilot_20261227.csv`, $n = 25$ records).
- **Crossref API** (`https://api.crossref.org/works`): Supplementary structured queries on Nov 2022–Dec 2026 journal articles (`src/01b_fetch_multi_db_candidates.py`), plus DOI existence, metadata, and update/retraction auditing (`src/02_check_retraction_and_verify_refs.py`).
- **PubMed Central E-utilities** (`https://eutils.ncbi.nlm.nih.gov/entrez/eutils/`): Supplementary open-access experimental article retrieval (`db=pmc`).
- **arXiv API** (`https://export.arxiv.org/api/query`): Supplementary preprint retrieval for recent AI-tutoring RCTs (explicitly tagged for sensitivity exclusion of non-peer-reviewed records).

## 2. UNESCO Institute for Statistics (UIS) SDG 4 Indicators
- **Official REST API Endpoint:** `https://api.uis.unesco.org/api/public/data/indicators`
- **Retrieval Script:** `src/04_merge_macro_education.py --fetch-uis-api`
- **Retrieval Date:** `2026-12-27`
- **Indicator Hierarchies:**
  - `sdg_4_a_1_school_internet` (Proportion of schools with access to Internet for pedagogical purposes, %): `SCHBSP.2T3.WINTERN` (all secondary) → fallback `SCHBSP.3.WINTERN` (upper secondary) → `SCHBSP.2.WINTERN` (lower secondary). Exact matched code is logged in `sdg_4_a_1_indicator_code`.
  - `sdg_4_1_2_completion_rate` (Completion rate, %): `CR.3` (upper secondary) → fallback `CR.2` (lower secondary). Exact matched code is logged in `sdg_4_1_2_indicator_code`.
- **Merge Key & Lag Rule:** Joined on `(iso3_country_code, data_collection_year)` using symmetric fallback window `0, -1, +1, -2, +2` (configured in `config/search_config.yaml`). Actual matched year and signed lag are recorded in `uis_matched_year` and `uis_year_lag`.

## 3. OECD PISA 2022 Country Baselines
- **Source:** OECD (2023), *PISA 2022 Results (Volume I): The State of Learning and Equity in Education*, Table I.B1.2.1–I.B1.2.3 (Mean mathematics and reading scores by country/economy, ISO 3166-1 alpha-3 codes).
- **File:** `data/raw/pisa_2022_country_baselines.csv` (gitignored raw staging table; non-participating countries remain `NA` and are not imputed).
- **Merge Key:** `iso3_country_code` (cross-sectional baseline benchmark).
- **Ecological Interpretation Caveat:** Country-level macro variables describe system-level educational context and must not be interpreted causally at the individual student level.

## 4. Retraction & Correction Auditing
- Every candidate DOI included in the synthesis or manuscript bibliography is audited against Crossref (`update-to`) and OpenAlex (`is_retracted`).
- Output table: `audited_outputs/tables/doi_retraction_audit.csv`.
- Known retracted benchmark record (`10.1057/s41599-025-04787-y`) and unresolvable 404 DOI (`10.59657/2993-0227.brs.26.041`) are excluded from `manuscript/references.bib` and quantitative synthesis.
