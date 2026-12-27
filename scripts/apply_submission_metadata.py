"""Switch manuscript/manuscript.qmd between double-blind anonymous and camera-ready modes.

Complies with GEMINI.md §4 (Double-Blind Peer Review Gate).
"""

from __future__ import annotations

import argparse
from pathlib import Path
import re
import sys


REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_MANUSCRIPT = REPO_ROOT / "manuscript" / "manuscript.qmd"
DEFAULT_CITATION_CFF = REPO_ROOT / "CITATION.cff"

PII_PATTERNS = [
    r"\bYamane\b",
    r"\bKoichi\b",
    r"0009-0007-8227-5727",
    r"netch-git",
    r"ky\.netch",
]


def parse_citation_cff(cff_path: Path) -> dict[str, str]:
    """Minimal dependency-free parser for CITATION.cff author metadata."""
    text = cff_path.read_text(encoding="utf-8")
    family = re.search(r"family-names:\s*(.+)", text)
    given = re.search(r"given-names:\s*(.+)", text)
    orcid = re.search(r'orcid:\s*"?([^"\n]+)"?', text)
    affiliation = re.search(r'affiliation:\s*"?([^"\n]+)"?', text)
    repo = re.search(r'repository-code:\s*"?([^"\n]+)"?', text)
    return {
        "name": f"{given.group(1).strip()} {family.group(1).strip()}" if (given and family) else "Author",
        "orcid": orcid.group(1).strip().replace("https://orcid.org/", "") if orcid else "",
        "affiliation": affiliation.group(1).strip() if affiliation else "Independent Researcher",
        "repo": repo.group(1).strip() if repo else "",
    }


def apply_mode(text: str, mode: str, cff_meta: dict[str, str]) -> str:
    """Replace the author block in YAML frontmatter according to mode."""
    author_pattern = r"(?m)^author:\n(?:[ \t]+[^\n]*\n)+"
    if mode == "anonymous":
        new_author_block = (
            "author:\n"
            '  - name: "Anonymous Author"\n'
            '    affiliation: "Affiliation withheld for double-anonymous peer review"\n'
        )
        text = re.sub(
            author_pattern,
            new_author_block,
            text,
            count=1,
        )
        # Remove camera-ready Acknowledgements / Data Availability URL block if present
        text = re.sub(
            r"(?ms)\n<!-- CAMERA-READY-METADATA-START -->.*?<!-- CAMERA-READY-METADATA-END -->\n?",
            "\n",
            text,
        )
        return text

    if mode == "camera-ready":
        orcid_line = f'    orcid: "{cff_meta["orcid"]}"\n' if cff_meta.get("orcid") else ""
        new_author_block = (
            "author:\n"
            f'  - name: "{cff_meta["name"]}"\n'
            f'    affiliation: "{cff_meta["affiliation"]}"\n'
            f"{orcid_line}"
        )
        text = re.sub(
            author_pattern,
            new_author_block,
            text,
            count=1,
        )
        text = re.sub(
            r"(?ms)\n<!-- CAMERA-READY-METADATA-START -->.*?<!-- CAMERA-READY-METADATA-END -->\n?",
            "\n",
            text,
        )
        if cff_meta.get("repo"):
            repo_block = (
                "\n<!-- CAMERA-READY-METADATA-START -->\n"
                "## Code and Data Availability\n\n"
                f"Reproducible pipeline scripts and configuration files are archived at {cff_meta['repo']}.\n"
                "<!-- CAMERA-READY-METADATA-END -->\n"
            )
            marker = "\n# References"
            if marker in text:
                text = text.replace(marker, repo_block + marker, 1)
            else:
                text = text.rstrip() + "\n" + repo_block
        return text

    raise ValueError(f"Unsupported mode: {mode}")


def find_pii_leaks(text: str) -> list[str]:
    hits: list[str] = []
    for pattern in PII_PATTERNS:
        for match in re.findall(pattern, text, flags=re.IGNORECASE):
            hits.append(match)
    return hits


def main() -> int:
    parser = argparse.ArgumentParser(description="Apply anonymous or camera-ready metadata to manuscript.qmd.")
    parser.add_argument("--file", type=Path, default=DEFAULT_MANUSCRIPT)
    parser.add_argument("--cff", type=Path, default=DEFAULT_CITATION_CFF)
    parser.add_argument("--mode", choices=["anonymous", "camera-ready"], default=None)
    parser.add_argument("--check-anonymous", action="store_true", help="Fail if PII leaks remain in manuscript.")
    args = parser.parse_args()

    if not args.file.is_file():
        print(f"[ERROR] Manuscript not found: {args.file}", file=sys.stderr)
        return 2

    text = args.file.read_text(encoding="utf-8")
    if args.mode is not None:
        cff_meta = parse_citation_cff(args.cff) if args.cff.is_file() else {}
        updated = apply_mode(text, args.mode, cff_meta)
        args.file.write_text(updated, encoding="utf-8")
        text = updated
        print(f"[OK] Applied mode '{args.mode}' to {args.file}")

    if args.check_anonymous:
        leaks = find_pii_leaks(text)
        if leaks:
            print("[FAIL] Personal identifiers detected in anonymous manuscript:")
            for leak in sorted(set(leaks)):
                print(f"  - {leak}")
            return 1
        print("[PASS] No personal identifiers detected in manuscript.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
