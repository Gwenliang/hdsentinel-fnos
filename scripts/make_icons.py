#!/usr/bin/env python3
"""Generate the hdsentinel-fnos application icons (64px / 256px)."""
from __future__ import annotations

import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parents[1]
OUT_APP = ROOT / "app" / "ui" / "images"
OUT_TOP = ROOT


def lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def gradient(size: int, c1: tuple[int, int, int], c2: tuple[int, int, int]) -> Image.Image:
    import numpy as np

    y, x = np.mgrid[0:size, 0:size]
    t = np.clip((x / size) * 0.58 + (y / size) * 0.42, 0.0, 1.0)
    arr = np.zeros((size, size, 3), dtype=np.uint8)
    for i in range(3):
        arr[:, :, i] = (c1[i] + (c2[i] - c1[i]) * t).astype(np.uint8)
    return Image.fromarray(arr, "RGB")


def rounded_mask(size: int, radius: int) -> Image.Image:
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, size - 1, size - 1), radius=radius, fill=255)
    return mask


def make_icon(size: int = 1024) -> Image.Image:
    s = size
    img = gradient(s, (7, 30, 60), (15, 62, 112)).convert("RGBA")

    # Ambient glows
    glow = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.ellipse((s * 0.06, s * 0.02, s * 0.68, s * 0.64), fill=(42, 171, 238, 95))
    gd.ellipse((s * 0.48, s * 0.46, s * 1.06, s * 1.02), fill=(18, 211, 158, 95))
    glow = glow.filter(ImageFilter.GaussianBlur(s * 0.12))
    img = Image.alpha_composite(img, glow)

    draw = ImageDraw.Draw(img, "RGBA")

    # Subtle inner border
    draw.rounded_rectangle(
        (s * 0.035, s * 0.035, s * 0.965, s * 0.965),
        radius=s * 0.205,
        outline=(255, 255, 255, 42),
        width=max(2, int(s * 0.007)),
    )

    # Platter
    cx, cy = s * 0.50, s * 0.47
    r_outer = s * 0.275
    draw.ellipse(
        (cx - r_outer, cy - r_outer, cx + r_outer, cy + r_outer),
        fill=(127, 211, 252, 16),
        outline=(125, 211, 252, 238),
        width=int(s * 0.062),
    )
    r_mid = s * 0.165
    draw.ellipse(
        (cx - r_mid, cy - r_mid, cx + r_mid, cy + r_mid),
        outline=(45, 212, 191, 180),
        width=max(2, int(s * 0.018)),
    )
    r_inner = s * 0.085
    draw.ellipse(
        (cx - r_inner, cy - r_inner, cx + r_inner, cy + r_inner),
        fill=(226, 244, 255, 240),
    )
    r_hub = s * 0.030
    draw.ellipse(
        (cx - r_hub, cy - r_hub, cx + r_hub, cy + r_hub),
        fill=(8, 35, 70, 255),
    )

    # Read arm: from the hub out to the upper-right edge
    arm = [
        (cx + s * 0.015, cy - s * 0.015),
        (cx + s * 0.185, cy - s * 0.185),
        (cx + s * 0.225, cy - s * 0.145),
        (cx + s * 0.045, cy + s * 0.035),
    ]
    draw.polygon(arm, fill=(240, 249, 255, 245))
    draw.line(
        [(cx + s * 0.185, cy - s * 0.185), (cx + s * 0.235, cy - s * 0.135)],
        fill=(240, 249, 255, 255),
        width=int(s * 0.028),
    )
    draw.ellipse(
        (cx + s * 0.185, cy - s * 0.205, cx + s * 0.285, cy - s * 0.105),
        fill=(14, 165, 233, 255),
    )
    # tiny highlight on the hub
    draw.arc(
        (cx - r_outer + s * 0.015, cy - r_outer + s * 0.015,
         cx + r_outer - s * 0.015, cy + r_outer - s * 0.015),
        start=208,
        end=292,
        fill=(255, 255, 255, 150),
        width=max(2, int(s * 0.016)),
    )

    # Status badge: green check
    bx, by, br = s * 0.765, s * 0.765, s * 0.150
    draw.ellipse((bx - br, by - br, bx + br, by + br), fill=(4, 120, 87, 255))
    draw.ellipse(
        (bx - br, by - br, bx + br, by + br),
        outline=(167, 243, 208, 245),
        width=max(2, int(s * 0.014)),
    )
    check = [
        (bx - s * 0.075, by + s * 0.005),
        (bx - s * 0.015, by + s * 0.065),
        (bx + s * 0.085, by - s * 0.055),
    ]
    draw.line(check, fill=(255, 255, 255, 255), width=int(s * 0.036), joint="curve")
    for px, py in (check[0], check[2]):
        rr = s * 0.018
        draw.ellipse((px - rr, py - rr, px + rr, py + rr), fill=(255, 255, 255, 255))

    # Round the outer corners.
    mask = rounded_mask(s, int(s * 0.215))
    out = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    out.paste(img, (0, 0), mask)
    return out


def main() -> None:
    OUT_APP.mkdir(parents=True, exist_ok=True)
    base = make_icon(1024)
    icon256 = base.resize((256, 256), Image.Resampling.LANCZOS)
    icon64 = base.resize((64, 64), Image.Resampling.LANCZOS)
    icon256.save(OUT_APP / "icon_256.png")
    icon64.save(OUT_APP / "icon_64.png")
    icon256.save(OUT_TOP / "ICON_256.PNG")
    icon64.save(OUT_TOP / "ICON.PNG")
    print("generated:", OUT_APP / "icon_64.png", OUT_APP / "icon_256.png")


if __name__ == "__main__":
    main()
