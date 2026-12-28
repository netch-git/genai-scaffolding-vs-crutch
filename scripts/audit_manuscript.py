"""Strict v3 manuscript self-audit ported from netch-git/ai-rhetoric-vs-substance.

Checks:
- Title has no colon / em-dash / en-dash / spaced hyphen two-part separator
- Abstract word count strictly within [min_abstract_words, max_abstract_words] (default 150-250)
- Zero unreplaced placeholders (unless --allow-draft)
- Zero forbidden domain leaks (AUDIT_FORBIDDEN_DOMAINS env var)
- Zero first-person plural pronouns (we/our/ours) in single-author prose
- Zero Gen-1 focal AI markers (from config/lexicons.yaml)
- Zero cliché implication phrases (from config/lexicons.yaml)
- Zero banned syntactic tells / AI clichés (from config/lexicons.yaml)
- Sentence length distribution (mean, SD) and total prose word count
"""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import re
import statistics
import sys
from typing import Any

try:
    import yaml
except ImportError:  # pragma: no cover
    yaml = None


REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_MANUSCRIPT = REPO_ROOT / "manuscript" / "manuscript.qmd"
DEFAULT_COVER_LETTER = REPO_ROOT / "manuscript" / "cover_letter_computers_and_education.md"
DEFAULT_LEXICONS = REPO_ROOT / "config" / "lexicons.yaml"

PLACEHOLDER_PATTERNS = [
    r"\bTODO\b",
    r"\bTBD\b",
    r"\bXXX\b",
    r"Replace this paragraph",
    r"Provide background, research gap",
    r"replace-with-personal-email",
    r"example\.com",
    r"register(?:\s+free)?\s+at\s+https://orcid\.org",
    r"insert\s+(?:DOI\s+)?prior\s+to\s+submission",
    r"to\s+be\s+inserted\s+upon\s+preprint\s+release",
    r"Author\s+reminder:",
    r"\{\{AUTHOR_[A-Z_]+\}\}",
    r"\{\{PREPRINT_DOI\}\}",
    r"\{\{REPO_URL\}\}",
]

FALLBACK_LEXICONS: dict[str, Any] = {
    "focal_ai_markers": {
        "delve": r"\bdelv(?:e|es|ed|ing)\b",
        "underscore": r"\bunderscor(?:e|es|ed|ing)\b",
        "meticulous": r"\bmeticulous(?:ly)?\b",
        "intricate": r"\bintricat(?:e|ely)\b|\bintricac(?:y|ies)\b",
        "pivotal": r"\bpivotal(?:ly)?\b",
        "tapestry": r"\btapestr(?:y|ies)\b",
        "realm": r"\brealms?\b",
        "testament": r"\btestaments?\b",
        "showcase": r"\bshowcas(?:e|es|ed|ing)\b",
        "commendable": r"\bcommendabl(?:e|y)\b",
        "crucial": r"\bcrucial(?:ly)?\b",
        "boast": r"\bboast(?:s|ed|ing)?\b",
    },
    "cliche_implication_markers": {
        "theoretical_and_practical_implications": r"\btheoretical\s+and\s+practical\s+implications?\b",
        "managerial_implications": r"\bmanagerial\s+implications?\b",
        "practical_implications": r"\bpractical\s+implications?\b",
        "bridges_the_gap": r"\bbridg(?:e|es|ed|ing)\s+(?:the|this)\s+(?:research\s+|literature\s+|knowledge\s+)?gap\b",
        "sheds_new_light_on": r"\bshed(?:s|ding)?\s+(?:new\s+|fresh\s+)?light\s+on\b",
        "valuable_insights": r"\bvaluable\s+insights?\b",
        "actionable_insights": r"\bactionable\s+insights?\b",
        "pave_the_way": r"\bpav(?:e|es|ed|ing)\s+the\s+way\b",
    },
    "banned_phrases": [
        "moreover",
        "furthermore",
        "additionally",
        "tapestry",
        "nuanced",
        "multifaceted",
        "foster",
        "landscape",
        "interplay",
        "imperative",
        "illuminating",
        "yet little is known",
        "at the same time",
        "meanwhile",
        "in this sense",
        "practical lesson is straightforward",
        "groundbreaking",
        "game-changer",
        "game-changing",
        "paradigm shift",
    ],
    "structural_patterns": {
        "two_part_title": r"[:\u2014\u2013]|\s-\s",
    },
}


def load_lexicons(lexicons_path: Path = DEFAULT_LEXICONS) -> dict[str, Any]:
    if yaml is not None and lexicons_path.is_file():
        data = yaml.safe_load(lexicons_path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data
    return FALLBACK_LEXICONS


def extract_yaml_field(text: str, field: str) -> str:
    fm_match = re.match(r"\A---\s*\n(.*?)\n---", text, flags=re.S)
    if not fm_match:
        return ""
    fm = fm_match.group(1)
    m = re.search(rf'^{re.escape(field)}:\s*"?([^"\n]+)"?\s*$', fm, flags=re.MULTILINE)
    return m.group(1).strip() if m else ""


def extract_abstract(text: str) -> str:
    """Extract the YAML abstract block from a Quarto markdown file."""
    match = re.search(r"^abstract:\s*\|\s*\n((?:[ \t]+.*\n?)+)", text, flags=re.MULTILINE)
    if not match:
        return ""
    lines = [line.strip() for line in match.group(1).splitlines()]
    return " ".join(line for line in lines if line)


def strip_markdown_prose(text: str) -> str:
    """Strip YAML frontmatter, code blocks, inline code, math, HTML comments, tables, and citations."""
    body = re.sub(r"\A---\s*\n.*?\n---\s*\n?", " ", text, count=1, flags=re.S)
    body = re.sub(r"```.*?```", " ", body, flags=re.S)
    body = re.sub(r"<!--.*?-->", " ", body, flags=re.S)
    body = re.sub(r"\$\$.*?\$\$", " ", body, flags=re.S)
    body = re.sub(r"\$[^$\n]+\$", " ", body)
    body = re.sub(r"`[^`]+`", " ", body)
    body = re.sub(r"!\[[^\]]*\]\([^)]+\)", " ", body)
    body = re.sub(r"\[[^\]]*@[a-zA-Z0-9_:-]+[^\]]*\]", " ", body)
    body = re.sub(r"@[a-zA-Z0-9_:-]+", " ", body)
    body = re.sub(r":::[^\n]*", " ", body)
    body = re.sub(r"^#+\s+.*$", " ", body, flags=re.MULTILINE)
    body = re.sub(r"^\|.*\|$", " ", body, flags=re.MULTILINE)
    return re.sub(r"\s+", " ", body).strip()


def scan_forbidden_domains(texts: list[str]) -> list[str]:
    raw = os.environ.get("AUDIT_FORBIDDEN_DOMAINS", "").strip()
    if not raw:
        return []
    domains = [d.strip().lower() for d in raw.split(",") if d.strip()]
    combined = "\n".join(texts).lower()
    return [d for d in domains if d in combined]


def audit_text(
    text: str,
    max_abstract_words: int = 250,
    min_abstract_words: int = 0,
    cover_text: str = "",
    lexicons: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Run v3 strict self-audit checks on manuscript text."""
    lex = lexicons or load_lexicons()

    title = extract_yaml_field(text, "title")
    two_part_pat = lex.get("structural_patterns", {}).get("two_part_title", r"[:\u2014\u2013]|\s-\s")
    has_colon_title = bool(title and re.search(two_part_pat, title))

    abstract = extract_abstract(text)
    abstract_words = len(abstract.split()) if abstract else 0
    abstract_issues: list[str] = []
    if abstract_words > max_abstract_words:
        abstract_issues.append(f"Abstract exceeds limit: {abstract_words} words > {max_abstract_words}")
    if min_abstract_words > 0 and abstract_words < min_abstract_words:
        abstract_issues.append(f"Abstract below minimum: {abstract_words} words < {min_abstract_words}")

    combined_raw = text + ("\n" + cover_text if cover_text else "")
    placeholders: list[str] = []
    for pattern in PLACEHOLDER_PATTERNS:
        for hit in re.findall(pattern, combined_raw, flags=re.IGNORECASE):
            placeholders.append(hit)

    domain_hits = scan_forbidden_domains([text, cover_text])

    body_prose = strip_markdown_prose(text)
    full_prose = (abstract + " " + body_prose).strip()

    focal_hits = {
        k: len(re.findall(pat, full_prose, flags=re.I))
        for k, pat in lex.get("focal_ai_markers", {}).items()
        if re.findall(pat, full_prose, flags=re.I)
    }
    implication_hits = {
        k: len(re.findall(pat, full_prose, flags=re.I))
        for k, pat in lex.get("cliche_implication_markers", {}).items()
        if re.findall(pat, full_prose, flags=re.I)
    }
    banned_hits = {
        p: len(re.findall(rf"\b{re.escape(p)}\b", full_prose, flags=re.I))
        for p in lex.get("banned_phrases", [])
        if re.findall(rf"\b{re.escape(p)}\b", full_prose, flags=re.I)
    }

    # Aggregate legacy cliches list for backwards-compatible tests
    cliches: list[str] = []
    for k, cnt in focal_hits.items():
        cliches.extend([k] * cnt)
    for k, cnt in implication_hits.items():
        cliches.extend([k] * cnt)
    for p, cnt in banned_hits.items():
        if p not in cliches:
            cliches.extend([p] * cnt)

    we_our_hits = len(re.findall(r"\b(?:we|our|ours)\b", full_prose, flags=re.I))

    words = re.findall(r"[A-Za-z]+(?:-[A-Za-z]+)*", full_prose)
    sents = [s.strip() for s in re.split(r"[.!?]+", full_prose) if len(s.split()) >= 4]
    sent_lens = [len(s.split()) for s in sents]
    mean_len = statistics.mean(sent_lens) if sent_lens else 0.0
    sd_len = statistics.stdev(sent_lens) if len(sent_lens) > 1 else 0.0

    return {
        "title": title,
        "has_colon_title": has_colon_title,
        "placeholders": placeholders,
        "domain_hits": domain_hits,
        "cliches": cliches,
        "focal_hits": focal_hits,
        "implication_hits": implication_hits,
        "banned_hits": banned_hits,
        "we_our_hits": we_our_hits,
        "abstract_words": abstract_words,
        "abstract_issues": abstract_issues,
        "total_words": len(words),
        "sentence_len_mean": round(mean_len, 1),
        "sentence_len_sd": round(sd_len, 1),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Strict v3 self-audit for manuscript.qmd.")
    parser.add_argument("--file", type=Path, default=DEFAULT_MANUSCRIPT)
    parser.add_argument("--cover-letter", type=Path, default=DEFAULT_COVER_LETTER)
    parser.add_argument("--lexicons", type=Path, default=DEFAULT_LEXICONS)
    parser.add_argument("--max-abstract-words", type=int, default=250)
    parser.add_argument("--min-abstract-words", type=int, default=150)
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
    cover_text = args.cover_letter.read_text(encoding="utf-8") if args.cover_letter.is_file() else ""
    lex = load_lexicons(args.lexicons)
    report = audit_text(
        text,
        max_abstract_words=args.max_abstract_words,
        min_abstract_words=args.min_abstract_words,
        cover_text=cover_text,
        lexicons=lex,
    )

    print("=== MANUSCRIPT v3 STRICT SELF-AUDIT REPORT ===")
    print(f"File: {args.file}")
    print(f"Title colon/dash: {report['has_colon_title']} (target: False)")
    print(f"Abstract words: {report['abstract_words']} (limit: {args.min_abstract_words}-{args.max_abstract_words})")
    print(f"Forbidden domain hits: {report['domain_hits']} (target: [])")
    print(f"Unreplaced placeholders: {len(report['placeholders'])} (target: 0)")
    if report["placeholders"]:
        print("  -> " + ", ".join(report["placeholders"]))
    print(f"First-person plural (we/our/ours): {report['we_our_hits']} (target: 0)")
    print(f"Gen-1 focal AI hits: {report['focal_hits']} (target: {{}})")
    print(f"Cliché implication hits: {report['implication_hits']} (target: {{}})")
    print(f"Banned syntactic tell hits: {report['banned_hits']} (target: {{}})")
    print(
        f"Total prose words: {report['total_words']:,} | "
        f"Sentence length: mean={report['sentence_len_mean']:.1f}, SD={report['sentence_len_sd']:.1f}"
    )
    for issue in report["abstract_issues"]:
        print(f"[ISSUE] {issue}")

    prose_ok = (
        (not report["has_colon_title"])
        and (not report["abstract_issues"])
        and (not report["domain_hits"])
        and (report["we_our_hits"] == 0)
        and (not report["focal_hits"])
        and (not report["implication_hits"])
        and (not report["banned_hits"])
    )
    ok = prose_ok and (args.allow_draft or not report["placeholders"])
    print(f"AUDIT STATUS: {'PASS' if ok else 'FAIL'}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
