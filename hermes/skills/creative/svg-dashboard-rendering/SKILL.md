---
name: svg-dashboard-rendering
description: "Chart PNGs from hand-built SVG when no plot lib exists."
version: 1.0.0
author: Hermes Agent
license: MIT
metadata:
  hermes:
    tags: [svg, chart, dashboard, png, telegram, visualization]
    related_skills: [alpaca-options-quant, cross-asset-graph, credit-spread-regime]
---

# SVG → PNG dashboards

Use when the user needs **an image of data** (candles, IV surface, GEX ladder, correlation graph, regime series) and the host has no matplotlib and no working browser. Hand-build one SVG string in Python, rasterise it, verify it, send it.

## When to Use

Load this when the answer is a picture rather than prose: candles, IV/vol surface, GEX ladder, correlation graph, regime time series, equity curves. Also load it when a previous chart was rejected as unreadable — the pitfalls below are the fix list.

Do **not** load it for architecture diagrams (`architecture-diagram`) or animated output (`manim-video`, `p5js`).

Typical trigger: any "lihat bentuknya / chart-nya / surface-nya" request where the underlying answer is numeric JSON.

## Procedure

1. **Get the numbers as JSON** from the domain CLI first (options/hyperliquid/yfinance/credit). Never draw from memory — every label must come from the payload.
2. **Build the SVG in Python** with `f'<svg ...>'` strings. Fixed canvas: 1440 × 880–900. Panels as explicit coordinate blocks (x0, y0, w, h) so each is independently debuggable.
3. **Rasterise with cairosvg** — it may live in a different venv than the project one; locate it rather than assuming:

```bash
find ~/.hermes ~/.local -maxdepth 8 -name cairosvg -type d 2>/dev/null | head -2
<that-venv>/bin/python -c 'import cairosvg; cairosvg.svg2png(url="chart.svg", write_to="chart.png", output_width=1440, output_height=880, background_color="#0b0e14")'
```

4. **Check the PNG with `vision_analyze` before sending.** Ask specifically for collisions, clipping, and unreadable labels. Expect 1–2 fix-and-rerender iterations; that loop is cheaper than one unreadable chart in the chat.
5. **Send** with `MEDIA:/abs/path.png` on its own line.

## Pitfalls that actually cost time

- **SVG is XML, not HTML — escape at the point of insertion, not from memory.** Define once
  `esc = lambda s: str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")` and wrap
  **every dynamic string** (axis labels, method tags, scenario copy) in it. The usual culprit is prose
  written inline or pulled from a payload — `close < 728`, `a <-> b` — which kills the render with
  `ExpatError: not well-formed (invalid token): line N, column M`; jump to that line and look for a raw
  `<` or `&`. Named entities beyond `&lt; &gt; &amp; &quot; &apos;` are undefined (`&ge;` throws), so
  write `≥` directly.
- **Give each label a fixed column instead of a free position.** For a level/bar panel the stable layout
  is: method tag left-aligned in its own band, price right-aligned in the next, then the bar, then the
  score/count outside the bar tip — and the spot badge parked in a *separate* column with a short leader
  line, because spot is the one label that moves between renders. Collision fix-loops come from letting
  any of those float.
- **`vision_analyze` verifies layout, not data.** It reliably finds collisions, clipping and unreadable
  labels, but it misreads digits and signs (a −161M bar came back as "−61M", 20.53 as "20.61"). Treat
  its numbers as noise and the source JSON as truth — never change a chart because the model's
  transcription of a label disagreed with the payload.
- **Label collisions are the default failure.** A value printed after a bar runs into the next group's label at that spacing. Put the value *inside* the bar (dark text, right-aligned) when the bar is wide, outside when it is narrow; widen group spacing rather than shrinking the font below ~10px.
- **Sparse matrices: plot the data points, not quads.** An IV surface with ~50 % missing cells renders as torn polygons and reads as broken. Draw a scatter with vertical stems to a base plane plus faint grid lines, and label it "titik = quote nyata, bukan interpolasi". Do not smooth or interpolate missing values to make it look complete.
- **Symmetric logs for mixed scales.** One dominant value (e.g. −2,119M next to −32M) flattens everything else on a linear axis; use a signed square-root scale and say so in the subtitle.
- **Print the sparsity where it matters.** A quote-count-per-row strip (`[1, 1, 3, 5, 4, ...]`) makes thin data obvious without a paragraph of caveats.

## Visual conventions (match the user's existing charts)

| Element | Value |
|---|---|
| background | `#0b0e14` |
| grid / axes | `#1c2333`, `#3a4356` |
| muted text | `#5b6478` (labels), `#8b93a7` (panel titles) |
| positive / up | `#2ec4a6` |
| negative / down | `#e8547a` |
| accent series | `#8b7bf7` |
| highlight / alert | `#f5b942` |
| fonts | `system-ui` for titles, `monospace` for numbers and axis ticks |

Title line: bold 21px. Subtitle line: monospace 11.5px with source, snapshot timestamp, and the known caveats — never a chart without provenance.
