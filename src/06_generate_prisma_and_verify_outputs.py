"""Generate PRISMA 2020 flow diagram (300 DPI) and verify submission outputs."""

from __future__ import annotations

import argparse
import csv
from pathlib import Path
import sys


REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_PRISMA_CSV = REPO_ROOT / "audited_outputs" / "tables" / "prisma_flow_counts.csv"
DEFAULT_PRISMA_FIG = REPO_ROOT / "audited_outputs" / "figures" / "fig1_prisma_flow.png"

REQUIRED_TABLES = [
    "doi_retraction_audit.csv",
    "coding_audit_summary.csv",
    "prisma_flow_counts.csv",
    "macro_merge_audit.csv",
    "study_characteristics_table.csv",
    "meta_summary_by_outcome.csv",
    "meta_regression_moderators.csv",
    "sensitivity_design_subgroups.csv",
    "publication_bias_and_sensitivity.csv",
    "leave_one_out_sensitivity.csv",
]

REQUIRED_FIGURES = [
    "fig1_prisma_flow.png",
    "fig2_forest_separated_outcomes.png",
    "fig3_guardrail_interaction.png",
    "fig4_contour_funnel.png",
]


def load_prisma_counts(prisma_csv: Path) -> dict[str, int]:
    counts: dict[str, int] = {}
    with prisma_csv.open("r", encoding="utf-8", newline="") as f:
        for row in csv.DictReader(f):
            stage = str(row.get("stage") or "").strip()
            val = str(row.get("count") or "0").strip()
            counts[stage] = int(float(val)) if val else 0
    return counts


def render_prisma_diagram(prisma_csv: Path, output_png: Path, dpi: int = 300) -> None:
    """Render a clean PRISMA 2020 flow diagram directly from prisma_flow_counts.csv."""
    import matplotlib.pyplot as plt
    from matplotlib.patches import FancyBboxPatch

    counts = load_prisma_counts(prisma_csv)
    identified = counts.get("identified", 0)
    dups = counts.get("duplicates_removed", 0)
    screened = counts.get("records_screened", 0)
    retracted = counts.get("retracted_excluded", 0)
    ta_excl = counts.get("title_abstract_excluded", 0)
    candidates = counts.get("full_text_candidates", 0)
    ft_excl = counts.get("full_text_excluded", 0)
    suppl = counts.get("supplementary_identified", 0)
    included = counts.get("studies_included", 0)
    effects = counts.get("effects_synthesized", 0)

    fig, ax = plt.subplots(figsize=(9.2, 7.0), dpi=dpi)
    ax.set_xlim(0, 10.6)
    ax.set_ylim(0, 9.2)
    ax.axis("off")

    def draw_box(x: float, y: float, w: float, h: float, text: str, fc: str = "#eef3f8") -> None:
        patch = FancyBboxPatch(
            (x, y),
            w,
            h,
            boxstyle="round,pad=0.12,rounding_size=0.12",
            facecolor=fc,
            edgecolor="#1f4e78",
            linewidth=1.35,
        )
        ax.add_patch(patch)
        ax.text(x + w / 2, y + h / 2, text, ha="center", va="center", fontsize=8.8, color="#111111")

    def arrow(x1: float, y1: float, x2: float, y2: float) -> None:
        ax.annotate(
            "",
            xy=(x2, y2),
            xytext=(x1, y1),
            arrowprops=dict(arrowstyle="->", color="#1f4e78", lw=1.35),
        )

    ax.text(
        5.3,
        8.8,
        "PRISMA 2020 Study Identification and Screening Flow",
        ha="center",
        va="center",
        fontsize=12,
        fontweight="bold",
        color="#1f4e78",
    )

    draw_box(0.6, 7.2, 4.1, 1.0, f"Records identified via databases\n(OpenAlex, Crossref, PMC, arXiv; n = {identified})", fc="#dce6f1")
    draw_box(5.7, 7.2, 4.2, 1.0, f"Duplicates removed\n(n = {dups})", fc="#f8f9fa")
    arrow(4.82, 7.7, 5.58, 7.7)

    draw_box(0.6, 5.5, 4.1, 1.0, f"Unique records screened\n(n = {screened})", fc="#dce6f1")
    arrow(2.65, 7.08, 2.65, 6.62)

    draw_box(5.7, 5.5, 4.2, 1.0, f"Excluded: Retracted records\n(n = {retracted})", fc="#fdeaea")
    arrow(4.82, 6.0, 5.58, 6.0)

    draw_box(0.6, 3.8, 4.1, 1.0, f"Full-text reports assessed\n(database; n = {candidates})", fc="#dce6f1")
    draw_box(5.7, 3.8, 4.2, 1.0, f"Excluded: Title/Abstract PICOS\n(n = {ta_excl})", fc="#f8f9fa")
    arrow(2.65, 5.38, 2.65, 4.92)
    arrow(4.82, 4.55, 5.58, 4.55)

    draw_box(5.7, 2.1, 4.2, 1.0, f"Excluded at full-text eligibility\n(n = {ft_excl}: no control, non-extractable,\nreview/protocol, or paywalled)", fc="#f8f9fa")
    arrow(4.82, 3.9, 5.58, 2.7)

    if suppl > 0:
        draw_box(5.7, 0.5, 4.2, 1.0, f"Citation chasing & other sources\n(verified eligible; n = {suppl})", fc="#fff2cc")
        arrow(5.58, 1.0, 4.82, 1.0)

    if included > 0:
        incl_text = f"Included in quantitative synthesis\n(studies = {included}; effect sizes k = {effects})"
    else:
        incl_text = "Included in quantitative synthesis\n(see meta_summary_by_outcome.csv)"
    draw_box(0.6, 0.5, 4.1, 1.15, incl_text, fc="#e2f0d9")
    arrow(2.65, 3.68, 2.65, 1.77)

    output_png.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(output_png, dpi=dpi, bbox_inches="tight", facecolor="white")
    plt.close(fig)


def verify_submission_outputs(tables_dir: Path, figures_dir: Path) -> list[str]:
    issues: list[str] = []
    for name in REQUIRED_TABLES:
        path = tables_dir / name
        if not path.is_file() or path.stat().st_size == 0:
            issues.append(f"Missing or empty table: {path}")
    for name in REQUIRED_FIGURES:
        path = figures_dir / name
        if not path.is_file() or path.stat().st_size == 0:
            issues.append(f"Missing or empty figure: {path}")
    return issues


def main() -> int:
    parser = argparse.ArgumentParser(description="Render PRISMA 2020 figure and verify audited outputs.")
    parser.add_argument("--prisma-csv", type=Path, default=DEFAULT_PRISMA_CSV)
    parser.add_argument("--output-png", type=Path, default=DEFAULT_PRISMA_FIG)
    parser.add_argument("--dpi", type=int, default=300)
    parser.add_argument("--verify-submission", action="store_true")
    parser.add_argument("--tables-dir", type=Path, default=REPO_ROOT / "audited_outputs" / "tables")
    parser.add_argument("--figures-dir", type=Path, default=REPO_ROOT / "audited_outputs" / "figures")
    args = parser.parse_args()

    if args.prisma_csv.is_file():
        render_prisma_diagram(args.prisma_csv, args.output_png, dpi=args.dpi)
        print(f"[OK] Rendered PRISMA diagram to {args.output_png}")
    elif not args.verify_submission:
        print(f"[ERROR] PRISMA CSV not found: {args.prisma_csv}", file=sys.stderr)
        return 1

    if args.verify_submission:
        issues = verify_submission_outputs(args.tables_dir, args.figures_dir)
        if issues:
            print("[FAIL] Submission output verification found missing artifacts:")
            for issue in issues:
                print(f"  - {issue}")
            return 1
        print("[OK] All required tables and figures exist and are non-empty.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
