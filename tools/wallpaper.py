#!/usr/bin/env python3
"""Make the chat's wallpaper tile from the supplied Dimensional symbol.   tools/wallpaper.py

frontend/assets/chat-wallpaper.svg holds the symbol's own shapes (copied as they are from
frontend/assets/dimensional-symbol.svg), twice, on the staggered grid of C2 in dim-playground/chat-variations
(the owner's choice of 2026-11-23: a step of 64 across, rows 46 apart, the mark 28 wide, Ink at 7 % on Bone),
scaled evenly and upright. The page tiles it and turns the whole layer (frontend/index.html, --wall-angle and
--wall-step), so that every mark is turned the same way, 30 degrees clockwise, as on the wallpaper before it.
Run it again if the artwork changes."""

from pathlib import Path
import re

ASSETS = Path(__file__).resolve().parents[1] / "frontend" / "assets"
#: The tile in its own units: one step wide (the distance between two marks in a row), two rows high (C2's grid).
STEP, ROW = 64.0, 46.0
#: The mark's width as a share of the step (the rest is clear space), and its tone.
MARK, INK, SHARE = 28.0 / 64.0, "#1A1A1A", 0.07


def tile() -> str:
    art = (ASSETS / "dimensional-symbol.svg").read_text()
    width, height = (float(v) for v in re.search(r'viewBox="0 0 ([\d.]+) ([\d.]+)"', art).groups())
    shapes = "".join(line.strip() for line in art.splitlines() if line.strip().startswith(("<path", "<rect")))
    k = MARK * STEP / width

    def at(cx: float, cy: float) -> str:
        return f'<use href="#mark" transform="translate({cx - width * k / 2:.4f} {cy - height * k / 2:.4f}) scale({k:.6f})"/>'

    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {STEP:g} {2 * ROW:.4f}">
<!-- The chat's wallpaper tile: the Dimensional symbol (dimensional-symbol.svg, its shapes as supplied), twice, staggered
     by half a step, scaled evenly to {MARK:.0%} of the step, upright, at {SHARE:.0%} of ink. The page turns the tiled layer.
     Made by tools/wallpaper.py. -->
<defs><g id="mark">{shapes}</g></defs>
<g fill="{INK}" fill-opacity="{SHARE}">
{at(STEP / 4, ROW / 2)}
{at(3 * STEP / 4, 3 * ROW / 2)}
</g>
</svg>
'''


if __name__ == "__main__":
    (ASSETS / "chat-wallpaper.svg").write_text(tile())
    print("wrote", ASSETS / "chat-wallpaper.svg")
