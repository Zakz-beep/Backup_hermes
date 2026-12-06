#!/usr/bin/env python3
"""Render a dark-theme candlestick + volume PNG from a hyperliquid_cli candles JSON.

Usage:
    python3 svg_candles.py 1h.json --tail 168 --title 'xyz:TSLA — Hyperliquid 1h' \
        --out /tmp/chart.png --level 415.52:support:#2ec4a6 --level 427.85:resistance:#e8547a

Input JSON shape: {"candles_tail": [{"t","o","h","l","c","v"}, ...], ...}
(the `candles` subcommand output, saved verbatim).

Requires cairosvg (pure wheel; system libcairo is present on this host). If the import
fails, install into the interpreter you run: `python3 -m pip install cairosvg`.
The Hermes tools python already has it; the project `.venv` does not.
"""

from __future__ import annotations

import argparse
import json
import math
import os


def build_svg(rows, title, subtitle, extra_levels, width=1240, height=660):
    pad_l, pad_r, pad_t = 58, 108, 54
    price_h, vol_h = 430, 110
    hi = max(r["h"] for r in rows)
    lo = min(r["l"] for r in rows)
    pad = (hi - lo) * 0.06
    hi += pad
    lo -= pad

    def x_of(i):
        return pad_l + (i + 0.5) * (width - pad_l - pad_r) / len(rows)

    def y_of(p):
        return pad_t + (hi - p) / (hi - lo) * price_h

    bar_w = max(1.6, (width - pad_l - pad_r) / len(rows) * 0.66)
    vol_max = max(r["v"] for r in rows) or 1.0
    vol_top = pad_t + price_h + 34

    def vy(v):
        return vol_top + (vol_h - v / vol_max * vol_h)

    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
           f'viewBox="0 0 {width} {height}">',
           f'<rect width="{width}" height="{height}" fill="#0b0e14"/>']

    # y grid every 10 price points, whichever decade fits the range
    step = 10 if (hi - lo) < 120 else (25 if (hi - lo) < 400 else 100)
    p = math.floor(lo / step) * step
    while p <= hi:
        y = y_of(p)
        if pad_t - 2 <= y <= pad_t + price_h + 2:
            out.append(f'<line x1="{pad_l}" y1="{y:.1f}" x2="{width - pad_r}" y2="{y:.1f}" '
                       f'stroke="#1c2333" stroke-width="1"/>')
            out.append(f'<text x="{pad_l - 10}" y="{y + 4:.1f}" fill="#5b6478" font-family="monospace" '
                       f'font-size="12" text-anchor="end">{p}</text>')
        p += step

    for i, r in enumerate(rows):
        col = "#2ec4a6" if r["c"] >= r["o"] else "#e8547a"
        x = x_of(i)
        out.append(f'<line x1="{x:.1f}" y1="{y_of(r["h"]):.1f}" x2="{x:.1f}" '
                   f'y2="{y_of(r["l"]):.1f}" stroke="{col}" stroke-width="1"/>')
        top = y_of(max(r["o"], r["c"]))
        bot = y_of(min(r["o"], r["c"]))
        out.append(f'<rect x="{x - bar_w / 2:.1f}" y="{top:.1f}" width="{bar_w:.1f}" '
                   f'height="{max(1.0, bot - top):.1f}" fill="{col}"/>')
        out.append(f'<rect x="{x - bar_w / 2:.1f}" y="{vy(r["v"]):.1f}" width="{bar_w:.1f}" '
                   f'height="{vol_top + vol_h - vy(r["v"]):.1f}" fill="{col}" opacity="0.45"/>')

    last = rows[-1]["c"]
    levels = [(last, f"last {last:.2f}", "#f0f3fa")]
    levels.append((max(r["h"] for r in rows), "period high", "#e8547a"))
    levels.append((min(r["l"] for r in rows), "period low", "#2ec4a6"))
    levels.extend(extra_levels)
    for price, label, colour in levels:
        y = y_of(price)
        if not (pad_t <= y <= pad_t + price_h):
            continue
        dash = "" if label.startswith("last") else ' stroke-dasharray="6 5"'
        out.append(f'<line x1="{pad_l}" y1="{y:.1f}" x2="{width - pad_r}" y2="{y:.1f}" '
                   f'stroke="{colour}" stroke-width="1.2"{dash} opacity="0.85"/>')
        out.append(f'<text x="{width - pad_r + 8}" y="{y + 4:.1f}" fill="{colour}" '
                   f'font-family="monospace" font-size="11">{label}</text>')

    stride = max(1, len(rows) // 7)
    for i in range(0, len(rows), stride):
        out.append(f'<text x="{x_of(i):.1f}" y="{height - 18}" fill="#5b6478" '
                   f'font-family="monospace" font-size="11" text-anchor="middle">'
                   f'{rows[i]["t"][5:16].replace("T", " ")}</text>')

    out.append(f'<text x="{pad_l}" y="30" fill="#e8eaf2" font-family="system-ui,sans-serif" '
               f'font-size="18" font-weight="600">{title}</text>')
    out.append(f'<text x="{pad_l}" y="48" fill="#5b6478" font-family="monospace" '
               f'font-size="11">{subtitle}</text>')
    out.append("</svg>")
    return "\n".join(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("json_file")
    ap.add_argument("--tail", type=int, default=168)
    ap.add_argument("--title", default="candles")
    ap.add_argument("--subtitle", default="24/7 · indicative · volume bottom")
    ap.add_argument("--out", required=True)
    ap.add_argument("--level", action="append", default=[],
                    help="price:label:colour  (colour optional, default #8b7bf7)")
    args = ap.parse_args()

    rows = json.load(open(args.json_file))["candles_tail"][-args.tail:]
    extra = []
    for spec in args.level:
        parts = spec.split(":")
        price = float(parts[0])
        label = parts[1] if len(parts) > 1 else f"{price:g}"
        colour = parts[2] if len(parts) > 2 else "#8b7bf7"
        extra.append((price, label, colour))

    svg = build_svg(rows, args.title, args.subtitle, extra)
    svg_path = os.path.splitext(args.out)[0] + ".svg"
    with open(svg_path, "w") as fh:
        fh.write(svg)

    try:
        import cairosvg
    except ImportError:
        raise SystemExit(
            f"cairosvg missing for {os.sys.executable}. SVG kept at {svg_path}.\n"
            "Install with: %s -m pip install cairosvg" % os.sys.executable
        )
    cairosvg.svg2png(url=svg_path, write_to=args.out, output_width=1240,
                     output_height=660, background_color="#0b0e14")
    print(args.out, os.path.getsize(args.out), "bytes")


if __name__ == "__main__":
    main()
