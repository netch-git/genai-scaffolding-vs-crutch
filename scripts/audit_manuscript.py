"""Audit manuscript/manuscript.qmd for placeholders, AI cliches, and abstract length.

Complies with GEMINI.md §4 (Manuscript & Submission Gate).
"""

from __future__ import annotations

import argparse
from pathlib import Path
import re
import sys


REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_MANUSCRIPT = REPO_ROOT / "manuscript" / "manuscript.qmd"

PLACEHOLDER_PATTERNS = [
    r"\bTODO\b",
    r"\bTBD\b",
    r"\bXXX\b",
    r"Replace this paragraph",
    r"Provide background, research gap",
]

AI_CLICHE_PATTERNS = [
    r"\bdelve(?:s|d|ing)?\b",
    r"\btapestry\b",
    r"\bgroundbreaking\b",
    r"\bgame-chang(?:er|ing)\b",
    r"\bpivotal\b",
    r"\btestament to\b",
    r"\bunderscore(?:s|d|ing)?\b",
    r"\brealm of\b",
    r"\bparadigm shift\b",
]


def extract_abstract(text: str) -> str:
    """Extract the YAML abstract block from a Quarto markdown file."""
    match = re.search(r"^abstract:\s*\|\s*\n((?:[ \t]+.*\n?)+)", text, flags=re.MULTILINE)
    if not match:
        return ""
    lines = [line.strip() for line in match.group(1).splitlines()]
    return " ".join(line for line in lines if line)


def audit_text(text: str, max_abstract_words: int = 250) -> dict[str, list[str] | int]:
    """Run placeholder, AI cliché, and abstract word-count checks on manuscript text."""
    placeholders: list[str] = []
    for pattern in PLACEHOLDER_PATTERNS:
        for hit in re.findall(pattern, text, flags=re.IGNORECASE):
            placeholders.append(hit)

    cliches: list[str] = []
    for pattern in AI_CLICHE_PATTERNS:
        for hit in re.findall(pattern, text, flags=re.IGNORECASE):
            cliches.append(hit)

    abstract = extract_abstract(text)
    abstract_words = len(abstract.split()) if abstract else 0
    abstract_issues: list[str] = []
    if abstract_words > max_abstract_words:
        abstract_issues.append(
            f"Abstract exceeds limit: {abstract_words} words > {max_abstract_words}"
        )

    return {
        "placeholders": placeholders,
        "cliches": cliches,
        "abstract_words": abstract_words,
        "abstract_issues": abstract_issues,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Audit manuscript.qmd before submission.")
    parser.add_argument("--file", type=Path, default=DEFAULT_MANUSCRIPT)
    parser.add_argument("--max-abstract-words", type=int, default=250)
    parser.add_argument(
        "--allow-draft",
        action="store_true",
        help="Report placeholders as warnings without failing exit code.",
    )
    args = parser.parse_args()

    if not args.file.is_file():
        print(f"[ERROR] Manuscript not found: {args.file}", file=sys.stderr)
        return 2

    text = args.file.read_text(encoding="utf-8")
    report = audit_text(text, max_abstract_words=args.max_abstract_words)

    print(f"[AUDIT] File: {args.file}")
    print(f"[AUDIT] Abstract words: {report['abstract_words']} / {args.max_abstract_words}")
    print(f"[AUDIT] Placeholders found: {len(report['placeholders'])}")
    if report["placeholders"]:
        print("  -> " + ", ".join(report["placeholders"]))
    print(f"[AUDIT] AI cliches found: {len(report['cliches'])}")
    if report["cliches"]:
        print("  -> " + ", ".join(report["cliches"]))
    for issue in report["abstract_issues"]:
        print(f"[AUDIT] {issue}")

    failed = bool(report["cliches"] or report["abstract_issues"])
    if report["placeholders"] and not args.allow_draft:
        failed = True

    if failed:
        print("[RESULT] FAIL")
        return 1
    print("[RESULT] PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
