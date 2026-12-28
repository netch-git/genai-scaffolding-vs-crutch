"""Unit tests for preparation artifacts, Colab notebook, and pipeline scripts."""

from __future__ import annotations

import csv
import importlib.util
import json
from pathlib import Path
import tempfile
import unittest


REPO_ROOT = Path(__file__).resolve().parent.parent


def load_module(module_name: str, rel_path: str):
    path = REPO_ROOT / rel_path
    spec = importlib.util.spec_from_file_location(module_name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Could not load module from {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class TestPreparationArtifacts(unittest.TestCase):
    def test_coding_schema_matches_extraction_template(self) -> None:
        schema_path = REPO_ROOT / "protocol" / "coding_schema.csv"
        template_path = REPO_ROOT / "data" / "templates" / "study_extraction_template.csv"

        with schema_path.open("r", encoding="utf-8", newline="") as f:
            schema_cols = [row["column_name"] for row in csv.DictReader(f)]
        with template_path.open("r", encoding="utf-8", newline="") as f:
            template_header = next(csv.reader(f))

        self.assertEqual(schema_cols, template_header)
        self.assertIn("guardrail_level", schema_cols)
        self.assertIn("outcome_type", schema_cols)
        self.assertIn("retraction_status", schema_cols)

    def test_colab_notebook_has_drive_clone_and_sync(self) -> None:
        nb_path = REPO_ROOT / "notebooks" / "colab_research_pipeline.ipynb"
        self.assertTrue(nb_path.is_file(), "Colab notebook missing")
        nb = json.loads(nb_path.read_text(encoding="utf-8"))
        self.assertEqual(nb.get("nbformat"), 4)
        self.assertGreaterEqual(len(nb.get("cells", [])), 9)

        joined_source = "\n".join(
            "".join(cell.get("source", [])) for cell in nb.get("cells", [])
        )
        self.assertIn("drive.mount", joined_source)
        self.assertIn("git", joined_source)
        self.assertIn("clone", joined_source)
        self.assertIn("pull", joined_source)
        self.assertIn("genai-scaffolding-vs-crutch", joined_source)
        self.assertIn("03_screen_and_prepare_coding.py", joined_source)
        self.assertIn("04_merge_macro_education.py", joined_source)
        self.assertIn("05_compute_effect_sizes_and_meta.R", joined_source)
        self.assertIn("apply_submission_metadata.py", joined_source)

    def test_audit_manuscript_detects_placeholders_and_cliches(self) -> None:
        mod = load_module("audit_manuscript", "scripts/audit_manuscript.py")
        dirty = "---\nabstract: |\n  TODO delve into this groundbreaking study.\n---\n"
        report = mod.audit_text(dirty, max_abstract_words=250)
        self.assertTrue(report["placeholders"])
        self.assertTrue(report["cliches"])

        clean = "---\nabstract: |\n  We synthesize experimental studies using three-level models.\n---\n"
        clean_report = mod.audit_text(clean, max_abstract_words=250)
        self.assertEqual(clean_report["placeholders"], [])
        self.assertEqual(clean_report["cliches"], [])
        self.assertEqual(clean_report["abstract_issues"], [])

    def test_openalex_normalize_work_row_and_abstract(self) -> None:
        mod = load_module("fetch_openalex", "src/01_fetch_openalex_pilot.py")
        sample = {
            "id": "https://openalex.org/W123",
            "doi": "https://doi.org/10.1073/pnas.2422633122",
            "title": "Sample Study",
            "publication_year": 2025,
            "publication_date": "2025-06-01",
            "type": "article",
            "is_retracted": False,
            "cited_by_count": 10,
            "primary_location": {"source": {"display_name": "PNAS"}},
            "authorships": [
                {"author": {"display_name": "A. Author"}, "countries": ["US", "TR"]}
            ],
            "open_access": {"oa_url": "https://example.org/paper.pdf"},
            "abstract_inverted_index": {"Generative": [0], "AI": [1], "scaffolds": [2], "learning.": [3]},
        }
        row = mod.normalize_work_row(sample)
        self.assertEqual(row["doi"], "10.1073/pnas.2422633122")
        self.assertEqual(row["author_countries"], "US;TR")
        self.assertEqual(row["journal_source"], "PNAS")
        self.assertFalse(row["is_retracted"])
        self.assertEqual(row["oa_url"], "https://example.org/paper.pdf")
        self.assertEqual(row["abstract"], "Generative AI scaffolds learning.")
        self.assertEqual(mod.reconstruct_abstract(None), "")

    def test_retraction_clean_doi(self) -> None:
        mod = load_module("check_retraction", "src/02_check_retraction_and_verify_refs.py")
        self.assertEqual(
            mod.clean_doi("https://doi.org/10.1057/s41599-025-04787-y "),
            "10.1057/s41599-025-04787-y",
        )
        self.assertEqual(
            mod.clean_doi("DOI:10.3389/feduc.2026.1971476"),
            "10.3389/feduc.2026.1971476",
        )

    def test_export_verified_bibtex_excludes_retracted_and_404(self) -> None:
        mod = load_module("check_retraction", "src/02_check_retraction_and_verify_refs.py")
        rows = [
            {
                "doi": "10.1073/pnas.2422633122",
                "crossref_found": True,
                "crossref_title": "Generative AI without guardrails can harm learning",
                "crossref_year": 2025,
                "crossref_authors": "Bastani, Hamsa and Bastani, Osbert",
                "crossref_journal": "PNAS",
                "crossref_volume": "122",
                "crossref_issue": "26",
                "crossref_pages": "e2422633122",
                "retraction_flag": "clean",
            },
            {
                "doi": "10.1057/s41599-025-04787-y",
                "crossref_found": True,
                "crossref_title": "RETRACTED ARTICLE",
                "crossref_year": 2025,
                "crossref_authors": "Wang, X.",
                "retraction_flag": "retracted",
            },
            {
                "doi": "10.59657/2993-0227.brs.26.041",
                "crossref_found": False,
                "crossref_title": "",
                "retraction_flag": "unknown",
            },
        ]
        with tempfile.TemporaryDirectory() as td:
            bib_path = Path(td) / "refs.bib"
            count = mod.export_verified_bibtex(rows, bib_path)
            content = bib_path.read_text(encoding="utf-8")
            self.assertEqual(count, 1)
            self.assertIn("bastani2025", content)
            self.assertNotIn("s41599-025-04787-y", content)
            self.assertNotIn("2993-0227", content)

    def test_screen_and_prepare_coding(self) -> None:
        mod = load_module("screen_coding", "src/03_screen_and_prepare_coding.py")
        cfg = {
            "literature_search": {
                "query_terms": {
                    "intervention": ["generative AI", "ChatGPT"],
                    "outcome": ["learning outcome", "exam"],
                    "design": ["RCT", "quasi-experimental"],
                }
            }
        }
        raw_rows = [
            {
                "doi": "10.1000/keep1",
                "title": "ChatGPT scaffolding RCT",
                "first_author": "Alice Smith",
                "publication_year": "2025",
                "publication_date": "2025-05-01",
                "journal_source": "J. Educ.",
                "is_retracted": "False",
                "abstract": "This RCT measures exam learning outcome using generative AI.",
            },
            {
                "doi": "https://doi.org/10.1000/keep1",  # duplicate
                "title": "ChatGPT scaffolding RCT",
                "first_author": "Alice Smith",
                "publication_year": "2025",
                "is_retracted": "False",
                "abstract": "Duplicate record.",
            },
            {
                "doi": "10.1000/retracted",
                "title": "Retracted ChatGPT study",
                "first_author": "Bob Lee",
                "publication_year": "2024",
                "is_retracted": "True",
                "abstract": "RCT exam learning outcome.",
            },
            {
                "doi": "10.1000/exclude_ta",
                "title": "ChatGPT policy opinion",
                "first_author": "Carol Kim",
                "publication_year": "2025",
                "is_retracted": "False",
                "abstract": "A conceptual essay discussing institutional ethics.",
            },
        ]
        prisma_rows, candidates = mod.screen_records(raw_rows, cfg, retraction_map={})
        counts = {r["stage"]: r["count"] for r in prisma_rows}
        self.assertEqual(counts["identified"], 4)
        self.assertEqual(counts["duplicates_removed"], 1)
        self.assertEqual(counts["records_screened"], 3)
        self.assertEqual(counts["retracted_excluded"], 1)
        self.assertEqual(counts["title_abstract_excluded"], 1)
        self.assertEqual(counts["full_text_candidates"], 1)
        self.assertEqual(len(candidates), 2)
        self.assertEqual(candidates[0]["screen_status"], "include_full_text_review")
        self.assertEqual(candidates[1]["screen_status"], "exclude_title_abstract")

    def test_merge_macro_education_fallback_lag(self) -> None:
        mod = load_module("merge_macro", "src/04_merge_macro_education.py")
        coded_rows = [
            {"study_id": "s1", "iso3_country_code": "TUR", "data_collection_year": "2024"},
            {"study_id": "s2", "iso3_country_code": "JPN", "data_collection_year": "2024"},
        ]
        uis_index = {
            ("TUR", 2023): {"sdg_4_a_1_school_internet": 88.5, "sdg_4_1_2_completion_rate": 91.2},
        }
        pisa_index = {
            "TUR": {"pisa_math_baseline": 453, "pisa_reading_baseline": 456, "pisa_ict_sdl": 0.1},
            "JPN": {"pisa_math_baseline": 536, "pisa_reading_baseline": 516, "pisa_ict_sdl": -0.2},
        }
        merged, audit = mod.merge_macro_datasets(coded_rows, uis_index, pisa_index, fallback_year_lag=2)
        self.assertEqual(merged[0]["sdg_4_a_1_school_internet"], 88.5)
        self.assertEqual(merged[0]["uis_matched_year"], 2023)
        self.assertEqual(merged[0]["uis_year_lag"], -1)
        self.assertEqual(merged[0]["pisa_math_baseline"], 453)
        self.assertEqual(merged[1]["sdg_4_a_1_school_internet"], "")
        self.assertEqual(merged[1]["pisa_math_baseline"], 536)
        audit_map = {r["dataset"]: r for r in audit}
        self.assertEqual(audit_map["unesco_uis_sdg_4_a_1_internet"]["matched_rows"], 1)
        self.assertEqual(audit_map["unesco_uis_sdg_4_1_2_completion"]["matched_rows"], 1)
        self.assertEqual(audit_map["oecd_pisa_2022"]["matched_rows"], 2)

    def test_apply_submission_metadata_anonymous_and_camera_ready(self) -> None:
        mod = load_module("apply_meta", "scripts/apply_submission_metadata.py")
        sample_qmd = (
            '---\n'
            'title: "Test"\n'
            'author:\n'
            '  - name: "Koichi Yamane"\n'
            '    affiliation: "Independent Researcher, Japan"\n'
            '    orcid: "0009-0007-8227-5727"\n'
            'date: "2026"\n'
            'format:\n'
            '  docx:\n'
            '    number-sections: true\n'
            '---\n\n'
            '# Introduction\n\n'
            'Body text preserved.\n\n'
            '# References\n'
        )
        cff_meta = mod.parse_citation_cff(REPO_ROOT / "CITATION.cff")
        anon = mod.apply_mode(sample_qmd, "anonymous", cff_meta)
        self.assertEqual(mod.find_pii_leaks(anon), [])
        self.assertIn("Anonymous Author", anon)
        self.assertIn('date: "2026"', anon)
        self.assertIn("format:", anon)
        self.assertEqual(anon.count("---"), 2)
        self.assertIn("Body text preserved.", anon)
        self.assertIn("# References", anon)

        cam = mod.apply_mode(anon, "camera-ready", cff_meta)
        self.assertIn("Koichi Yamane", cam)
        self.assertIn("0009-0007-8227-5727", cam)
        self.assertIn("netch-git", cam)
        self.assertEqual(cam.count("---"), 2)
        self.assertIn("Body text preserved.", cam)

    def test_r_script_and_prisma_verifier(self) -> None:
        r_script = REPO_ROOT / "src" / "05_compute_effect_sizes_and_meta.R"
        self.assertTrue(r_script.is_file())
        r_text = r_script.read_text(encoding="utf-8")
        self.assertIn("rma.mv", r_text)
        self.assertIn("clubSandwich", r_text)
        self.assertIn("selmodel", r_text)
        self.assertIn("CR2", r_text)

        mod = load_module("prisma_verify", "src/06_generate_prisma_and_verify_outputs.py")
        self.assertIn("study_characteristics_table.csv", mod.REQUIRED_TABLES)
        self.assertIn("sensitivity_design_subgroups.csv", mod.REQUIRED_TABLES)
        with tempfile.TemporaryDirectory() as td:
            issues = mod.verify_submission_outputs(Path(td), Path(td))
            self.assertGreaterEqual(len(issues), len(mod.REQUIRED_TABLES))

    def test_audit_v3_strict_rules(self) -> None:
        mod = load_module("audit_manuscript", "scripts/audit_manuscript.py")
        bad_doc = (
            '---\n'
            'title: "Scaffolding or Crutch: A Study"\n'
            'abstract: |\n'
            '  We delve into our findings. Furthermore, this offers valuable insights.\n'
            '---\n\n'
            'Moreover, our results underscore the tapestry of learning.\n'
        )
        rep = mod.audit_text(bad_doc, max_abstract_words=250, min_abstract_words=150)
        self.assertTrue(rep["has_colon_title"])
        self.assertGreaterEqual(rep["we_our_hits"], 3)
        self.assertIn("delve", rep["focal_hits"])
        self.assertIn("valuable_insights", rep["implication_hits"])
        self.assertIn("furthermore", rep["banned_hits"])
        self.assertIn("moreover", rep["banned_hits"])
        self.assertTrue(rep["abstract_issues"])

    def test_uis_api_parser_priority(self) -> None:
        mod = load_module("merge_macro", "src/04_merge_macro_education.py")
        idx: dict = {}
        recs_primary = [{"geoUnit": "TUR", "year": 2023, "value": 95.123}]
        recs_fallback = [{"geoUnit": "TUR", "year": 2023, "value": 80.0}, {"geoUnit": "DEU", "year": 2023, "value": 99.5}]
        a1 = mod.parse_uis_api_records(recs_primary, "sdg_4_a_1_school_internet", "SCHBSP.2T3.WINTERN", idx)
        a2 = mod.parse_uis_api_records(recs_fallback, "sdg_4_a_1_school_internet", "SCHBSP.3.WINTERN", idx)
        self.assertEqual(a1, 1)
        self.assertEqual(a2, 1)
        self.assertEqual(idx[("TUR", 2023)]["sdg_4_a_1_school_internet"], 95.12)
        self.assertEqual(idx[("TUR", 2023)]["sdg_4_a_1_indicator_code"], "SCHBSP.2T3.WINTERN")
        self.assertEqual(idx[("DEU", 2023)]["sdg_4_a_1_indicator_code"], "SCHBSP.3.WINTERN")

    def test_openalex_build_params_includes_all_query_groups(self) -> None:
        mod = load_module("fetch_openalex", "src/01_fetch_openalex_pilot.py")
        cfg = {
            "project": {"mode": "pilot"},
            "literature_search": {
                "publication_year_min": 2022,
                "publication_month_min": 11,
                "publication_year_max": 2026,
                "query_terms": {
                    "intervention": ["generative AI", "ChatGPT"],
                    "outcome": ["learning outcome*"],
                    "mechanism_context": ["scaffolding", "guardrail*"],
                    "design": ["RCT", "quasi-experimental"],
                },
            },
        }
        params = mod.build_openalex_params(cfg, mode="pilot", per_page=20, page=1)
        flt = params["filter"]
        self.assertIn("from_publication_date:2022-11-01", flt)
        self.assertIn("to_publication_date:2026-12-31", flt)
        self.assertIn('"scaffolding"', flt)
        self.assertIn('"guardrail"', flt)
        self.assertIn('"RCT"', flt)
        self.assertIn('"quasi-experimental"', flt)
        self.assertIn(" AND ", flt)


if __name__ == "__main__":
    unittest.main()
