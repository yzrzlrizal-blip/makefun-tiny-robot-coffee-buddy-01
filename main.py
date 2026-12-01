#!/usr/bin/env python3
"""Tiny Robot Coffee Buddy — draws one square PNG to /output/entry.png.

Pure Python standard library only (zlib, struct, math, os). No network,
no files outside this repo, deterministic output: fixed geometry, no
randomness, no timestamps. Renders at 2x supersampling and downsamples
for tidy edges, then encodes the PNG by hand.
"""

import math
import os
import struct
import zlib

# ---------------------------------------------------------------- canvas
SS = 2                      # supersampling factor
OUT_W = 1024
OUT_H = 1024
W = OUT_W * SS
H = OUT_H * SS

canvas = bytearray(W * H * 3)


def _row_bytes(y, color):
    """One full-width row of pixels in `color` (bytes object)."""
    r, g, b = color
    return bytes((r, g, b)) * W


def fill_rect(x0, y0, x1, y1, color):
    """Fill an axis-aligned rect; coords in 1024-space, edges clipped."""
    ax0 = max(0, int(x0 * SS))
    ay0 = max(0, int(y0 * SS))
    ax1 = min(W, int(math.ceil(x1 * SS)))
    ay1 = min(H, int(math.ceil(y1 * SS)))
    if ax1 <= ax0 or ay1 <= ay0:
        return
    r, g, b = color
    run = bytes((r, g, b)) * (ax1 - ax0)
    base = ay0 * W * 3
    step = W * 3
    off0 = ax0 * 3
    for y in range(ay0, ay1):
        o = base + (y - ay0) * step + off0
        canvas[o:o + len(run)] = run


def _hspan(y, x0, x1, color):
    """Fill one horizontal span on scanline y (already in device px)."""
    if y < 0 or y >= H:
        return
    ax0 = max(0, int(x0))
    ax1 = min(W, int(math.ceil(x1)))
    if ax1 <= ax0:
        return
    r, g, b = color
    run = bytes((r, g, b)) * (ax1 - ax0)
    o = (y * W + ax0) * 3
    canvas[o:o + len(run)] = run


def fill_circle(cx, cy, r, color):
    """Filled circle; coords in 1024-space."""
    cr = r * SS
    ccx = cx * SS
    ccy = cy * SS
    y0 = int(math.floor(ccy - cr))
    y1 = int(math.ceil(ccy + cr))
    for y in range(max(0, y0), min(H, y1 + 1)):
        dy = (y + 0.5) - ccy
        dx = math.sqrt(max(0.0, cr * cr - dy * dy))
        _hspan(y, ccx - dx, ccx + dx, color)


def fill_ellipse(cx, cy, rx, ry, color):
    """Filled axis-aligned ellipse; coords in 1024-space."""
    crx = rx * SS
    cry = ry * SS
    ccx = cx * SS
    ccy = cy * SS
    y0 = int(math.floor(ccy - cry))
    y1 = int(math.ceil(ccy + cry))
    for y in range(max(0, y0), min(H, y1 + 1)):
        dy = ((y + 0.5) - ccy) / cry
        if abs(dy) >= 1.0:
            continue
        dx = crx * math.sqrt(max(0.0, 1.0 - dy * dy))
        _hspan(y, ccx - dx, ccx + dx, color)


def fill_poly(points, color):
    """Filled polygon (convex or concave) via scanline intersections."""
    pts = [(x * SS, y * SS) for (x, y) in points]
    ys = [p[1] for p in pts]
    y0 = int(math.floor(min(ys)))
    y1 = int(math.ceil(max(ys)))
    n = len(pts)
    for y in range(max(0, y0), min(H, y1 + 1)):
        yc = y + 0.5
        xs = []
        for i in range(n):
            x0, yy0 = pts[i]
            x1, yy1 = pts[(i + 1) % n]
            if (yy0 <= yc < yy1) or (yy1 <= yc < yy0):
                t = (yc - yy0) / (yy1 - yy0)
                xs.append(x0 + t * (x1 - x0))
        xs.sort()
        for i in range(0, len(xs) - 1, 2):
            _hspan(y, xs[i], xs[i + 1], color)


def disc(cx, cy, r, color):
    """Filled disc shortcut (same as fill_circle)."""
    fill_circle(cx, cy, r, color)


def dot_chain(points, radius, color):
    """Draw a smooth thick stroke through points as overlapping discs."""
    for (x, y) in points:
        disc(x, y, radius, color)


def polyline(points, width, color):
    """Thick polyline with round caps/joins, via discs along segments."""
    r = width / 2.0
    for i in range(len(points) - 1):
        x0, y0 = points[i]
        x1, y1 = points[i + 1]
        dist = math.hypot(x1 - x0, y1 - y0)
        steps = max(2, int(dist / max(1.0, r * 0.6)) + 1)
        for s in range(steps + 1):
            t = s / steps
            disc(x0 + (x1 - x0) * t, y0 + (y1 - y0) * t, r, color)
    disc(points[-1][0], points[-1][1], r, color)


def quad_bezier(p0, p1, p2, steps):
    pts = []
    for i in range(steps + 1):
        t = i / steps
        u = 1.0 - t
        x = u * u * p0[0] + 2 * u * t * p1[0] + t * t * p2[0]
        y = u * u * p0[1] + 2 * u * t * p1[1] + t * t * p2[1]
        pts.append((x, y))
    return pts


def heart(cx, cy, s, fill, outline=None):
    """Little heart centred at (cx, cy), size s (half-width)."""
    if outline is not None:
        heart(cx, cy, s * 1.18, outline, None)
    disc(cx - s * 0.42, cy - s * 0.28, s * 0.52, fill)
    disc(cx + s * 0.42, cy - s * 0.28, s * 0.52, fill)
    fill_poly([(cx - s * 0.88, cy - s * 0.02),
               (cx + s * 0.88, cy - s * 0.02),
               (cx, cy + s * 0.92)], fill)


def blend(a, b, t):
    """Linear blend of two RGB colours; t=0 -> a, t=1 -> b."""
    return (round(a[0] + (b[0] - a[0]) * t),
            round(a[1] + (b[1] - a[1]) * t),
            round(a[2] + (b[2] - a[2]) * t))


# ---------------------------------------------------------------- palette
CREAM_TOP = (255, 243, 220)
CREAM_BOT = (255, 229, 192)
GLOW = (255, 250, 233)
OUTLINE = (74, 46, 31)          # warm dark brown outlines
TEAL = (63, 167, 160)
TEAL_DARK = (43, 133, 128)
TEAL_LIGHT = (127, 207, 197)
FACE = (255, 248, 232)
EYE = (43, 43, 51)
BLUSH = (247, 168, 160)
AMBER = (255, 176, 66)
AMBER_LIGHT = (255, 214, 130)
CUP = (224, 120, 64)
CUP_DARK = (198, 96, 48)
COFFEE = (90, 52, 32)
COFFEE_LIGHT = (140, 88, 52)
STEAM = (255, 250, 238)
STEAM_SOFT = (246, 231, 210)
SHADOW = (233, 206, 172)
PINK = (244, 130, 130)
BEAN = (111, 66, 38)
BEAN_LIGHT = (150, 98, 60)
POT = (205, 105, 70)
LEAF = (96, 160, 90)
LEAF_DARK = (74, 134, 74)


# ---------------------------------------------------------------- scene
def draw_background():
    # Uniform warm cream, then a soft radial glow behind the robot that
    # fades to exactly the background colour so no ring edge shows.
    fill_rect(0, 0, OUT_W, OUT_H, (255, 241, 214))
    steps = 64
    for i in range(steps, 0, -1):
        t = i / steps
        r = 520 * t
        c = blend(GLOW, (255, 241, 214), t * t)
        fill_circle(512, 505, r, c)


def draw_ground_shadow():
    fill_ellipse(512, 884, 268, 40, SHADOW)
    fill_ellipse(512, 880, 235, 32, blend(SHADOW, CREAM_BOT, 0.45))


def draw_plant():
    # Little potted plant, bottom-left corner, out of the robot's way:
    # three separate rounded leaves on thin stems, terracotta pot.
    polyline([(150, 838), (150, 800)], 8, LEAF_DARK)
    polyline([(138, 838), (128, 806)], 7, LEAF_DARK)
    polyline([(162, 838), (174, 808)], 7, LEAF_DARK)
    fill_ellipse(150, 792, 22, 32, LEAF)
    fill_ellipse(124, 800, 18, 28, LEAF_DARK)
    fill_ellipse(176, 800, 18, 28, LEAF)
    fill_poly([(118, 838), (182, 838), (172, 884), (128, 884)], POT)
    fill_rect(114, 832, 186, 844, blend(POT, (255, 255, 255), 0.25))


def draw_bean(cx, cy, s):
    fill_ellipse(cx, cy, s, s * 0.68, BEAN)
    fill_ellipse(cx - s * 0.18, cy - s * 0.14, s * 0.55, s * 0.36, BEAN_LIGHT)


def draw_antenna():
    polyline([(512, 372), (512, 284)], 16, OUTLINE)
    polyline([(512, 372), (512, 284)], 9, TEAL_DARK)
    disc(512, 264, 36, AMBER_LIGHT)     # warm halo
    disc(512, 264, 25, AMBER)
    disc(512, 258, 12, (255, 232, 170))


def draw_ears():
    for ex in (284, 740):
        disc(ex, 600, 30, OUTLINE)
        disc(ex, 600, 22, TEAL)
        disc(ex, 600, 10, TEAL_LIGHT)


def draw_body():
    # Round little body with a thick clean outline.
    fill_ellipse(512, 600, 238, 258, OUTLINE)
    fill_ellipse(512, 600, 226, 246, TEAL)
    # Soft belly patch, lighter teal, low on the body.
    fill_ellipse(512, 712, 128, 96, TEAL_LIGHT)
    fill_ellipse(512, 706, 128, 88, TEAL_LIGHT)


def draw_feet():
    for fx in (428, 596):
        fill_ellipse(fx, 842, 58, 30, OUTLINE)
        fill_ellipse(fx, 840, 50, 23, TEAL_DARK)


def draw_face():
    # Cream face panel.
    fill_ellipse(512, 452, 172, 132, OUTLINE)
    fill_ellipse(512, 452, 160, 121, FACE)
    # Big glossy eyes.
    for ex in (448, 576):
        fill_ellipse(ex, 448, 35, 46, OUTLINE)
        fill_ellipse(ex, 448, 29, 40, EYE)
        disc(ex - 10, 432, 11, (255, 255, 255))
        disc(ex + 9, 462, 5, (255, 255, 255))
    # Rosy blush cheeks.
    fill_ellipse(398, 528, 30, 18, BLUSH)
    fill_ellipse(626, 528, 30, 18, BLUSH)
    # Happy open smile.
    pts = quad_bezier((470, 522), (512, 566), (554, 522), 24)
    dot_chain(pts, 8, OUTLINE)
    pts2 = quad_bezier((474, 520), (512, 558), (550, 520), 24)
    dot_chain(pts2, 4, OUTLINE)


def draw_arms_and_cup():
    # Stubby arms reaching in from the sides, behind the cup.
    polyline([(306, 664), (360, 700), (420, 722)], 58, OUTLINE)
    polyline([(306, 664), (360, 700), (420, 722)], 46, TEAL)
    polyline([(718, 664), (664, 700), (604, 722)], 58, OUTLINE)
    polyline([(718, 664), (664, 700), (604, 722)], 46, TEAL)
    # Cup handle (right side), drawn as a thick C curve.
    hpts = quad_bezier((626, 690), (700, 700), (690, 752), 14)
    hpts += quad_bezier((690, 752), (676, 776), (622, 758), 10)
    polyline(hpts, 30, OUTLINE)
    polyline(hpts, 20, CUP)
    # Cup body: trapezoid with a rounded bottom.
    fill_poly([(386, 652), (638, 652), (612, 798), (412, 798)], OUTLINE)
    fill_poly([(394, 660), (630, 660), (606, 790), (418, 790)], CUP)
    disc(512, 792, 96, OUTLINE)          # rounded bottom edge
    disc(512, 792, 88, CUP)
    fill_poly([(394, 660), (630, 660), (606, 790), (418, 790)], CUP)
    # Cream band across the cup.
    fill_poly([(398, 706), (626, 706), (620, 742), (404, 742)], (255, 244, 222))
    # Little heart on the band — the cup loves the robot too.
    heart(512, 724, 13, PINK)
    # Coffee surface, dark and glossy.
    fill_ellipse(512, 658, 118, 22, OUTLINE)
    fill_ellipse(512, 657, 110, 17, COFFEE)
    fill_ellipse(496, 654, 42, 7, COFFEE_LIGHT)
    # Hands wrapped around the cup.
    for hx in (412, 612):
        disc(hx, 722, 34, OUTLINE)
        disc(hx, 722, 26, TEAL)
        disc(hx, 722, 12, TEAL_LIGHT)


def draw_steam():
    # Two curls drifting well outward so they never touch the face.
    left = []
    for i in range(21):
        t = i / 20.0
        y = 646 - 168 * t
        x = 388 - 66 * t + 18 * math.sin(t * math.pi * 1.8)
        left.append((x, y))
    right = []
    for i in range(21):
        t = i / 20.0
        y = 646 - 176 * t
        x = 626 + 74 * t + 18 * math.sin(t * math.pi * 1.8 + 0.6)
        right.append((x, y))
    for pts in (left, right):
        polyline(pts, 22, STEAM_SOFT)
        polyline(pts, 12, STEAM)
    # A tiny pink heart riding the top of the right curl.
    heart(708, 448, 15, PINK, OUTLINE)


def draw_sparkles():
    # Two small floating hearts for extra coziness, clear of the robot.
    heart(268, 392, 16, PINK)
    heart(768, 330, 13, PINK)


def draw():
    draw_background()
    draw_ground_shadow()
    draw_plant()
    draw_bean(862, 856, 30)
    draw_bean(912, 884, 22)
    draw_bean(96, 884, 22)
    draw_antenna()
    draw_ears()
    draw_body()
    draw_feet()
    draw_face()
    draw_arms_and_cup()
    draw_steam()
    draw_sparkles()


# ---------------------------------------------------------------- output
def downsample():
    """Average each 2x2 block of the supersampled canvas -> 1024x1024 RGB."""
    out = bytearray(OUT_W * OUT_H * 3)
    src = canvas
    for oy in range(OUT_H):
        sy = oy * SS
        orow = oy * OUT_W * 3
        srow0 = sy * W * 3
        srow1 = (sy + 1) * W * 3
        for ox in range(OUT_W):
            sx = ox * SS * 3
            o = orow + ox * 3
            out[o] = (src[srow0 + sx] + src[srow0 + sx + 3] +
                      src[srow1 + sx] + src[srow1 + sx + 3] + 2) // 4
            out[o + 1] = (src[srow0 + sx + 1] + src[srow0 + sx + 4] +
                          src[srow1 + sx + 1] + src[srow1 + sx + 4] + 2) // 4
            out[o + 2] = (src[srow0 + sx + 2] + src[srow0 + sx + 5] +
                          src[srow1 + sx + 2] + src[srow1 + sx + 5] + 2) // 4
    return bytes(out)


def png_bytes(rgb, width, height):
    raw = bytearray()
    stride = width * 3
    for y in range(height):
        raw.append(0)  # filter: none
        raw += rgb[y * stride:(y + 1) * stride]
    comp = zlib.compress(bytes(raw), 9)

    def chunk(tag, data):
        c = struct.pack(">I", len(data)) + tag + data
        return c + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) +
            chunk(b"IDAT", comp) + chunk(b"IEND", b""))


def main():
    draw()
    rgb = downsample()
    data = png_bytes(rgb, OUT_W, OUT_H)
    outdir = "/output"
    os.makedirs(outdir, exist_ok=True)
    path = os.path.join(outdir, "entry.png")
    with open(path, "wb") as f:
        f.write(data)
    print("wrote %s (%d bytes)" % (path, len(data)))


if __name__ == "__main__":
    main()
