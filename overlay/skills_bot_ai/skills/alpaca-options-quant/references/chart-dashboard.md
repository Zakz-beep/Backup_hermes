# Options Dashboard Rendering — GEX ladder + IV surface

Use when the user wants to *see* positioning ("mapping key level gex", "iv surface") or when
Telegram delivery beats a wall of numbers. One PNG beats four messages.

## Interpreter and rasterizer

Neither the project `.venv` nor Hermes's own `python3` has matplotlib. `cairosvg` exists on this host but
the interpreter that owns it **moves** — after a tool upgrade the Hermes tools python can lose it while
another venv (an installed `uv tool` venv, e.g. openviking) gains it. Resolve at runtime, never hardcode:

```bash
P=$(for c in ~/.local/share/uv/tools/*/bin/python $(ls ~/.hermes/tools/python-*/bin/python3 2>/dev/null); do
      "$c" -c 'import cairosvg' 2>/dev/null && { echo "$c"; break; }; done)
$P -c 'import cairosvg; cairosvg.svg2png(url="chart.svg", write_to="chart.png", output_width=1460, output_height=880, background_color="#0b0e14")'
```

If nothing on the host imports it, install into the interpreter that does have pip
(`$P -m pip install cairosvg` — pure wheel, the system libcairo is enough).

Build the SVG in Python `str.format`/f-strings, write it to scratch, then convert. Keep both files
in the scratch dir so a re-render after a label fix costs nothing.

## Layout that works (1460x880, bg #0b0e14)

- Left third-to-half: horizontal GEX ladder — strikes on y, USD M on x, bars centered on zero,
teal positive / red negative, spot as a solid white line, call wall / put wall / flip as dashed
lines with labels in a right-hand gutter.
- Top right: IV heatmap — rows are expiries (DTE labels), columns are the `k_grid` values, cell text
is IV%. Colour ramp blue→amber, cell text dark above ~60 IV, light below.
- Bottom right: ATM term curve with the slope and `calendar_arb_violations` count printed beneath it.
- Header: symbol, spot, contract count, feed, snapshot timestamp — provenance on the image itself,
because the PNG travels without the message that qualified it.

## Pitfalls (each cost a re-render)

- **Escape XML in every label.** Ticker pairs and comparisons naturally contain `<` and `>` (`SPY<->QQQ`, `p < 0.05`); raw inside `<text>` they fail as `not well-formed (invalid token)`, and HTML-only entities fail as `undefined entity` (`&ge;`, `&nbsp;`). XML defines only `&lt; &gt; &amp; &quot; &apos;` — map `<`, `>`, `&` to those and write everything else (≥, −, Δ, ρ) as literal Unicode. One bad glyph aborts the entire render, and the traceback points at a line number, not the offending character.
- **Right-gutter labels overflow into the neighbouring panel's header.** Cap the chart's right padding
around 90px and draw a `#0b0e14` backing rect behind every label.
- **Value labels on long bars collide with those gutter labels.** Put the number inside the bar
(dark text) once the bar exceeds ~78px, outside otherwise.
- **Strike labels crowd.** Sort by strike, then skip any label whose y is within ~11px of the previous
one; otherwise 430/432/435 print on top of each other.
- **Heatmap cell text disappears** if you use light text on the amber end of the ramp.
- **Always re-render and check with `vision_analyze` before sending.** Ask it specifically about
label overlap, not just "does it look right" — clipped axis text is the standard failure.

## Candle charts

Do not hand-roll these: `hyperliquid-ohlcv/scripts/svg_candles.py` already builds a dark candle +
volume PNG with level lines from a saved `candles_tail` JSON, and it rasterizes on its own.
