"""Dessine docs/resultats.svg à partir des notes brutes."""
from pathlib import Path

from reliability_bench import compare
from reliability_bench.data import load_config

NAMES = ("baseline", "verified", "repaired")
SERIES = (("measured", "Toutes les réponses", "#257de0"),
          ("usable", "Sans les formats invalides", "#f47230"))
WIDTH, LEFT, PLOT, BAR = 760, 92, 236, 18
PANEL = 370


def bar(x: float, y: float, width: float, color: str) -> str:
    return (f'<path d="M{x} {y}h{width - 4:.1f}a4 4 0 0 1 4 4v{BAR - 8}a4 4 0 0 1 -4 4'
            f'h{4 - width:.1f}z" fill="{color}"/>')


def text(x: float, y: float, content: str, color: str = "#191919", **attributes) -> str:
    extra = "".join(f' {k.replace("_", "-")}="{v}"' for k, v in attributes.items())
    return f'<text x="{x:.1f}" y="{y:.1f}" fill="{color}"{extra}>{content}</text>'


def main() -> None:
    root = Path(__file__).resolve().parents[1]
    runs = load_config(root / "config.yaml").runs_per_question
    values = {}
    for name in NAMES:
        evaluation = compare.Evaluation(root / "results" / name)
        for scenario, _, _ in SERIES:
            outcomes = evaluation.outcomes(scenario)
            steady = compare.consistent(outcomes, runs if scenario == "measured" else None)
            right, total = compare.accuracy(outcomes)
            values[name, scenario] = (right / total, sum(steady.values()) / len(steady))

    parts = [text(16, 30, "L'avance de repaired disparaît sans les formats invalides",
                  font_size=17, font_weight=600)]
    x = 16
    for _, label, color in SERIES:
        parts += [f'<rect x="{x}" y="46" width="12" height="12" rx="3" fill="{color}"/>',
                  text(x + 18, 56, label, "#666666")]
        x += 170
    for panel, title in enumerate(("Exactitude", "Constance, 5 passages justes sur 5")):
        x0 = panel * PANEL + LEFT
        parts.append(text(x0, 92, title, font_weight=600))
        for tick in (0, 50, 100):
            tx = x0 + PLOT * tick / 100
            parts += [f'<path d="M{tx} 102v170" stroke="#e7e7e7"/>',
                      text(tx, 290, f"{tick} %", "#666666", text_anchor="middle")]
        for row, name in enumerate(NAMES):
            y = 112 + row * 54
            parts.append(text(x0 - 8, y + BAR + 5, name, text_anchor="end"))
            for i, (scenario, _, color) in enumerate(SERIES):
                value, top = values[name, scenario][panel], y + i * (BAR + 2)
                parts += [bar(x0, top, PLOT * value, color),
                          text(x0 + PLOT * value + 6, top + 14, f"{100 * value:.0f} %")]
    summary = ". ".join(
        f"{name} : exactitude {100 * values[name, s][0]:.0f} %, constance {100 * values[name, s][1]:.0f} % ({label.lower()})"
        for name in NAMES for s, label, _ in SERIES)
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {WIDTH} 306" width="{WIDTH}" '
           f'font-family="Arial, Helvetica, sans-serif" font-size="13" role="img">\n<title>{summary}</title>\n'
           f'<rect width="{WIDTH}" height="306" fill="#ffffff"/>\n' + "\n".join(parts) + "\n</svg>\n")
    (root / "docs" / "resultats.svg").write_text(svg, encoding="utf-8")


if __name__ == "__main__":
    main()
