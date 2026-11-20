#!/usr/bin/env python3
"""Make the chat's wallpaper tile from the supplied Dimensional symbol.   tools/wallpaper.py

frontend/assets/chat-wallpaper.svg holds the symbol's own shapes (copied as they are from
frontend/assets/dimensional-symbol.svg), twice, staggered by half a tile, scaled evenly, with clear space, at 5 %
of ink. Run it again if the artwork changes."""

from pathlib import Path
import re

ASSETS = Path(__file__).resolve().parents[1] / "frontend" / "assets"
TILE_W, TILE_H, MARK_W, INK, SHARE = 132, 92, 34, "#1A1A1A", 0.05


def tile() -> str:
    art = (ASSETS / "dimensional-symbol.svg").read_text()
    width = float(re.search(r'viewBox="0 0 ([\d.]+) ([\d.]+)"', art).group(1))
    shapes = "".join(line.strip() for line in art.splitlines() if line.strip().startswith(("<path", "<rect")))
    k = MARK_W / width
    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {TILE_W} {TILE_H}" width="{TILE_W}" height="{TILE_H}">
<!-- The chat's wallpaper tile: the Dimensional symbol (dimensional-symbol.svg, its shapes as supplied), twice, staggered by
     half a tile, scaled evenly to {MARK_W} px wide, with clear space around each, at 5 % of ink. Made by tools/wallpaper.py. -->
<defs><g id="mark">{shapes}</g></defs>
<g fill="{INK}" fill-opacity="{SHARE}">
<use href="#mark" transform="translate(16 16) scale({k:.6f})"/>
<use href="#mark" transform="translate({16 + TILE_W // 2} {16 + TILE_H // 2}) scale({k:.6f})"/>
</g>
</svg>
'''


if __name__ == "__main__":
    (ASSETS / "chat-wallpaper.svg").write_text(tile())
    print("wrote", ASSETS / "chat-wallpaper.svg")
