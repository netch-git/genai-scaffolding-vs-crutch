"""Unit tests for preparation artifacts, Colab notebook, and pipeline scripts."""

from __future__ import annotations

import csv
import importlib.util
import json
from pathlib import Path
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
        self.assertGreaterEqual(len(nb.get("cells", [])), 5)

        joined_source = "\n".join(
            "".join(cell.get("source", [])) for cell in nb.get("cells", [])
        )
        self.assertIn("drive.mount", joined_source)
        self.assertIn("git", joined_source)
        self.assertIn("clone", joined_source)
        self.assertIn("pull", joined_source)
        self.assertIn("genai-scaffolding-vs-crutch", joined_source)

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

    def test_openalex_normalize_work_row(self) -> None:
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
        }
        row = mod.normalize_work_row(sample)
        self.assertEqual(row["doi"], "10.1073/pnas.2422633122")
        self.assertEqual(row["author_countries"], "US;TR")
        self.assertEqual(row["journal_source"], "PNAS")
        self.assertFalse(row["is_retracted"])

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
