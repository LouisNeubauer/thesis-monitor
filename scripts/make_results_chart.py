"""Draw the README chart: how often the AI judges and Keystone gave each status.

Reads reports/<run>/metrics.json (written by eval.run_eval) and writes an SVG
picture. Plain Python, no plotting package.

Run from the repo root:  .venv/bin/python -m scripts.make_results_chart [run-name]
"""
import json
import sys

from thesis_monitor.config import REPO_ROOT

OUT = REPO_ROOT / "docs" / "img" / "results_by_status.svg"
STATUSES = [("INVALIDATED", "Invalidated"), ("TO_REVIEW", "To review"), ("ON_TRACK", "On track")]
SERIES = [("human", "AI judges", "#257de0"), ("agent", "Keystone", "#f47230")]
INK, MUTED, GRID = "#191919", "#666666", "#e6e6e6"
W, H = 720, 420
LEFT, RIGHT, TOP, BOTTOM = 56, 24, 96, 92  # room for the title, axis labels and the note
BAR, GAP = 64, 2                           # bar width, gap between the two bars of a group


def bar(x: float, y: float, w: float, h: float, color: str) -> str:
    """A bar with rounded top corners, standing on the x axis."""
    r = min(4, h)
    return (f'<path d="M{x},{y + h} V{y + r} Q{x},{y} {x + r},{y} H{x + w - r} '
            f'Q{x + w},{y} {x + w},{y + r} V{y + h} Z" fill="{color}"/>')


def chart(counts: dict, run_name: str) -> str:
    n_checks = sum(counts["human"].values())
    top = max(counts[key].get(s, 0) for key, _, _ in SERIES for s, _ in STATUSES)
    y_max = (top // 10 + 1) * 10
    plot_h, plot_w = H - TOP - BOTTOM, W - LEFT - RIGHT
    base = TOP + plot_h
    scale = plot_h / y_max
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" role="img" '
        f'font-family="system-ui, -apple-system, Segoe UI, Helvetica, Arial, sans-serif">',
        f'<title>Status calls over the {n_checks} checks of run {run_name}: AI judges and Keystone</title>',
        f'<rect width="{W}" height="{H}" rx="12" fill="#ffffff"/>',
        f'<text x="{LEFT}" y="34" font-size="17" font-weight="600" fill="{INK}">'
        f'How the AI judges and Keystone rated the {n_checks} checks</text>',
        f'<text x="{LEFT}" y="56" font-size="13" fill="{MUTED}">'
        f'Number of checks given each status, run {run_name}</text>',
    ]
    x = LEFT
    for _, name, color in SERIES:  # legend
        parts.append(f'<rect x="{x}" y="70" width="12" height="12" rx="3" fill="{color}"/>'
                     f'<text x="{x + 18}" y="81" font-size="13" fill="{INK}">{name}</text>')
        x += 110
    for tick in range(0, y_max + 1, 10):  # grid lines and y labels
        y = base - tick * scale
        parts.append(f'<line x1="{LEFT}" x2="{W - RIGHT}" y1="{y}" y2="{y}" stroke="{GRID}"/>'
                     f'<text x="{LEFT - 8}" y="{y + 4}" font-size="12" text-anchor="end" fill="{MUTED}">{tick}</text>')
    group = plot_w / len(STATUSES)
    for i, (status, label) in enumerate(STATUSES):
        x0 = LEFT + i * group + (group - 2 * BAR - GAP) / 2
        for j, (key, _, color) in enumerate(SERIES):
            value = counts[key].get(status, 0)
            bx, h = x0 + j * (BAR + GAP), value * scale
            parts.append(bar(bx, base - h, BAR, h, color))
            parts.append(f'<text x="{bx + BAR / 2}" y="{base - h - 6}" font-size="14" font-weight="600" '
                         f'text-anchor="middle" fill="{INK}">{value}</text>')
        parts.append(f'<text x="{x0 + BAR + GAP / 2}" y="{base + 22}" font-size="14" text-anchor="middle" '
                     f'fill="{INK}">{label}</text>')
    judges_quiet = counts["human"].get("NO_NEW_EVIDENCE", 0)
    keystone_quiet = counts["agent"].get("UNCERTAIN", 0) + counts["agent"].get("NO_NEW_EVIDENCE", 0)
    keystone_why = " or ".join(word for key, word in (("UNCERTAIN", "uncertain"), ("NO_NEW_EVIDENCE", "no new evidence"))
                               if counts["agent"].get(key)) or "none"
    parts.append(f'<text x="{LEFT}" y="{H - 34}" font-size="12" fill="{MUTED}">Not shown: the judges gave no '
                 f'status on {judges_quiet} checks (no new evidence) and Keystone on {keystone_quiet} ({keystone_why}).</text>')
    parts.append(f'<text x="{LEFT}" y="{H - 16}" font-size="12" fill="{MUTED}">The judges are an AI too, so the '
                 f'bars compare two AIs. Neither set of bars is a human answer.</text>')
    parts.append("</svg>")
    return "\n".join(parts) + "\n"


def main() -> None:
    run_name = sys.argv[1] if len(sys.argv) > 1 else "v1"
    counts = json.loads((REPO_ROOT / "reports" / run_name / "metrics.json").read_text())["label_counts"]
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(chart(counts, run_name))
    for key, name, _ in SERIES:
        print(name + ": " + ", ".join(f"{label} {counts[key].get(s, 0)}" for s, label in STATUSES))
    print(f"wrote {OUT.relative_to(REPO_ROOT)}")


if __name__ == "__main__":
    main()
