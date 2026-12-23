# genai-scaffolding-vs-crutch

**Scaffolding or Crutch? A Multilevel Meta-Analysis Separating Guardrails and Unassisted Assessment in Generative AI-Supported Learning, Integrated with Cross-National Education Indicators**

生成AI学習支援は「学習の足場」か「松葉杖」か：ガードレール有無・テスト時点（支援あり vs. なし）を分離した多層メタ分析と国際教育統計のクロスレベル検証

* **Origin Archive**: [`netch-git/paper-idea-archive`](https://github.com/netch-git/paper-idea-archive) (`005`)
* **Base Constitution**: [`netch-git/paper-template`](https://github.com/netch-git/paper-template)

---

## Overview

This repository houses a reproducible, zero-survey / zero-experiment research pipeline combining:
1. **Outcome-Separated Three-Level Meta-Analysis** (`metafor` + `clubSandwich` CR2 RVE): Synthesizing RCTs and quasi-experimental studies (Nov 2022–Dec 2026) into three strictly separated outcomes—(a) *assisted practice performance*, (b) *unassisted immediate posttest*, and (c) *unassisted delayed retention test (≥ 1 week)*—with explicit retraction/correction auditing (excluding retracted works such as Wang & Fan, 2025).
2. **Guardrail & Macro Education Moderation**: Testing `guardrail_level` (unconstrained / prompt-restricted / built-in scaffolding) and merging country × year indicators from **UNESCO UIS SDG 4** (e.g., Indicator 4.a.1 school internet connectivity) and **OECD PISA 2022** national literacy/ICT baselines.

## Target Journals (Subscription Hybrid / Zero-APC Track)

1. **Computers & Education** (Elsevier / Hybrid OA, $0 subscription track)
2. **British Journal of Educational Technology** (Wiley / Hybrid OA, $0 subscription track)
3. **Computers in Human Behavior** (Elsevier / Hybrid OA, $0 subscription track)

## Open Data Sources

* **UNESCO UIS Bulk Data Download (SDG 4)**: [UNESCO UIS Bulk Data Download](https://databrowser.uis.unesco.org/documentation/bulk)
* **OECD PISA 2022 Database**: [OECD PISA 2022 Database](https://www.oecd.org/en/data/datasets/pisa-2022-database.html)
* **OpenAlex API / Semantic Scholar / PubMed / Crossref / arXiv / PsyArXiv / J-STAGE** (zero-cost bibliographic retrieval + retraction screening)

## Repository Layout

```text
genai-scaffolding-vs-crutch/
├── GEMINI.md                  # Research & reproducibility constitution
├── CITATION.cff               # Software & citation metadata
├── config/
│   └── search_config.yaml     # Externalized PRISMA query, PICOS & open-data config
├── protocol/
│   ├── proposal.md            # Full research proposal & OSF pre-registration draft
│   └── coding_schema.csv      # Extraction column definitions & allowed values
├── data/
│   └── templates/
│       └── study_extraction_template.csv
├── notebooks/
│   └── colab_research_pipeline.ipynb  # Google Drive mount, clone/sync & pilot runner
├── src/                       # Numbered reproducible pipeline scripts (01_*, 02_*, ...)
├── scripts/
│   └── audit_manuscript.py    # Placeholder, AI cliché & abstract length audit
├── audited_outputs/
│   ├── figures/               # Publication-ready 300 DPI figures
│   └── tables/                # Audited CSV summary tables
├── manuscript/
│   ├── _quarto.yml
│   └── manuscript.qmd         # Single-source manuscript (docx / pdf / tex)
└── tests/
    ├── test_smoke.py          # Repository & compliance smoke tests
    └── test_pipeline_prep.py  # Schema, notebook & helper unit tests
```

## Google Colab Execution (Drive Clone & Sync)

Open `notebooks/colab_research_pipeline.ipynb` in Google Colab to execute API retrieval, retraction auditing, and tests without consuming local quota:

1. Mounts Google Drive and clones `netch-git/genai-scaffolding-vs-crutch` into `/content/drive/MyDrive/repos/genai-scaffolding-vs-crutch` (or runs `git pull --ff-only` if already cloned and clean).
2. Reads optional secrets (`OPENALEX_API_KEY`, `CROSSREF_MAILTO`, `GITHUB_TOKEN`) from Colab Secrets.
3. Runs unit tests, DOI retraction audit (`audited_outputs/tables/doi_retraction_audit.csv`), OpenAlex pilot fetch (`data/raw/`), and manuscript audit.

## Setup & Verification

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python3 -m unittest discover -s tests -v
python3 scripts/audit_manuscript.py --allow-draft
```
