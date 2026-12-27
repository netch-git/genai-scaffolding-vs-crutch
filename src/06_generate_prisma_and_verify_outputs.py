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
    "prisma_flow_counts.csv",
    "macro_merge_audit.csv",
    "meta_summary_by_outcome.csv",
    "meta_regression_moderators.csv",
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

    fig, ax = plt.subplots(figsize=(8.5, 6.2), dpi=dpi)
    ax.set_xlim(0, 10)
    ax.set_ylim(0, 8)
    ax.axis("off")

    def draw_box(x: float, y: float, w: float, h: float, text: str, fc: str = "#eef3f8") -> None:
        patch = FancyBboxPatch(
            (x, y),
            w,
            h,
            boxstyle="round,pad=0.12,rounding_size=0.12",
            facecolor=fc,
            edgecolor="#1f4e78",
            linewidth=1.4,
        )
        ax.add_patch(patch)
        ax.text(x + w / 2, y + h / 2, text, ha="center", va="center", fontsize=9.5, color="#111111")

    def arrow(x1: float, y1: float, x2: float, y2: float) -> None:
        ax.annotate(
            "",
            xy=(x2, y2),
            xytext=(x1, y1),
            arrowprops=dict(arrowstyle="->", color="#1f4e78", lw=1.4),
        )

    ax.text(5.0, 7.6, "PRISMA 2020 Study Identification and Screening Flow", ha="center", va="center", fontsize=12, fontweight="bold", color="#1f4e78")

    draw_box(0.7, 6.0, 4.0, 1.0, f"Records identified via OpenAlex API\n(n = {identified})", fc="#dce6f1")
    draw_box(5.7, 6.0, 3.6, 1.0, f"Duplicates removed\n(n = {dups})", fc="#f8f9fa")
    arrow(4.82, 6.5, 5.58, 6.5)

    draw_box(0.7, 4.2, 4.0, 1.0, f"Unique records screened\n(n = {screened})", fc="#dce6f1")
    arrow(2.7, 5.88, 2.7, 5.32)

    draw_box(5.7, 4.2, 3.6, 1.0, f"Excluded: Retracted records\n(n = {retracted})", fc="#fdeaea")
    arrow(4.82, 4.7, 5.58, 4.7)

    draw_box(5.7, 2.4, 3.6, 1.0, f"Excluded: Title/Abstract PICOS\n(n = {ta_excl})", fc="#f8f9fa")
    arrow(2.7, 4.08, 2.7, 3.52)
    arrow(4.82, 2.9, 5.58, 2.9)

    draw_box(0.7, 2.4, 4.0, 1.0, f"Full-text eligibility candidates\n(n = {candidates})", fc="#e2f0d9")

    draw_box(0.7, 0.7, 4.0, 1.0, "Included in quantitative synthesis\n(see meta_summary_by_outcome.csv)", fc="#e2f0d9")
    arrow(2.7, 2.28, 2.7, 1.82)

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
