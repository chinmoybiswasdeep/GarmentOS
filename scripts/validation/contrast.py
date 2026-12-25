"""WCAG 2.2 contrast of the web app's colour pairs, read from the theme in styles.css.

Run: .venv/bin/python scripts/validation/contrast.py   (exit 1 if a pair is below its minimum)

Text needs 4.5:1 (1.4.3). Control borders, focus rings and chart marks need 3:1 against what is next to them
(1.4.11). Translucent white text on the sidebar is blended before it is measured. This checks the pairs the
components use; it does not prove every screen conforms.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

CSS = Path(__file__).resolve().parents[2] / "apps/textileflow/frontend/src/styles.css"

# (foreground, background, minimum, where it is used)
PAIRS = [
    ("ink", "canvas", 4.5, "body text on the page background"),
    ("ink", "surface", 4.5, "text in panels and tables"),
    ("ink", "surface-muted", 4.5, "text in table headers and hovered rows"),
    ("muted", "surface", 4.5, "secondary text in panels"),
    ("muted", "canvas", 4.5, "page notes"),
    ("muted", "surface-muted", 4.5, "table header labels, plain tags"),
    ("primary", "surface", 4.5, "links in panels"),
    ("primary", "canvas", 4.5, "links on the page background"),
    ("white", "primary", 4.5, "primary button text"),
    ("white", "primary-hover", 4.5, "primary button text, hovered"),
    ("sidebar-text", "sidebar", 4.5, "selected navigation entry"),
    ("sidebar-text/80", "sidebar", 4.5, "navigation entries"),
    ("sidebar-text/60", "sidebar", 4.5, "navigation group names"),
    ("good", "good-wash", 4.5, "success tag"),
    ("warn", "warn-wash", 4.5, "warning tag and notices"),
    ("bad", "bad-wash", 4.5, "danger tag and error messages"),
    ("info", "info-wash", 4.5, "information tag"),
    ("bad", "surface", 4.5, "danger text in panels"),
    ("good", "surface", 4.5, "success text in panels"),
    ("warn", "canvas", 4.5, "mode notice in the top bar"),
    ("control", "surface", 3.0, "input and button borders"),
    ("focus", "surface", 3.0, "focus ring on panels"),
    ("focus", "canvas", 3.0, "focus ring on the page background"),
    ("sidebar-mark", "sidebar", 3.0, "focus ring in the navigation"),
    ("sidebar-mark", "sidebar", 3.0, "selected navigation marker"),
    ("series-1", "surface", 3.0, "chart series 1"),
    ("series-2", "surface", 3.0, "chart series 2"),
    ("series-3", "surface", 3.0, "chart series 3"),
    ("series-4", "surface", 3.0, "chart series 4"),
    ("series-5", "surface", 3.0, "chart series 5"),
]


def tokens() -> dict[str, str]:
    text = CSS.read_text()
    found = dict(re.findall(r"--(?:color-)?([a-z0-9-]+):\s*(#[0-9a-fA-F]{6})", text))
    found["white"] = "#ffffff"
    return found


def rgb(hex_: str) -> tuple[float, float, float]:
    return tuple(int(hex_[i : i + 2], 16) / 255 for i in (1, 3, 5))  # type: ignore[return-value]


def blend(fg: str, bg: str, alpha: float) -> tuple[float, float, float]:
    f, b = rgb(fg), rgb(bg)
    return tuple(alpha * x + (1 - alpha) * y for x, y in zip(f, b, strict=True))  # type: ignore[return-value]


def luminance(c: tuple[float, float, float]) -> float:
    lin = [x / 12.92 if x <= 0.04045 else ((x + 0.055) / 1.055) ** 2.4 for x in c]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def ratio(a: tuple[float, float, float], b: tuple[float, float, float]) -> float:
    la, lb = sorted((luminance(a), luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def main() -> int:
    t = tokens()
    failed = 0
    print("| Foreground | Background | Ratio | Minimum | Use |\n|---|---|---|---|---|")
    for fg, bg, minimum, use in PAIRS:
        name, _, alpha = fg.partition("/")
        colour = blend(t[name], t[bg], int(alpha) / 100) if alpha else rgb(t[name])
        r = ratio(colour, rgb(t[bg]))
        ok = r >= minimum
        failed += not ok
        print(f"| {fg} | {bg} | {r:.2f} | {minimum} | {use}{'' if ok else ' **below minimum**'} |")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
