---
name: cross-asset-graph
description: Maps linear (Pearson, OLS beta) and non-linear (Spearman, Distance Correlation dCor, lower-tail coupling, vol spillover) relationships and 20d vs 90d regime shifts across SPY, QQQ, VIX, TLT, GLD, DXY, WTI, and BTC.
---

# Cross-Asset Linear & Non-Linear Knowledge Graph Skill

Read `context/cross-asset-knowledge-graph.md` for structural asset roles before synthesizing daily reports.

## Quick Command

```bash
~/skills_bot_ai/.venv/bin/python ~/skills_bot_ai/tools/cross_asset_graph_cli.py --short-window 20 --long-window 90 --min-strength 0.25
```

Custom universe & windows:
```bash
~/skills_bot_ai/.venv/bin/python ~/skills_bot_ai/tools/cross_asset_graph_cli.py --symbols SPY,QQQ,^VIX,TLT,GLD,NVDA,BTC-USD --short-window 15 --long-window 60
```

## How to Interpret
- **`regime_shifts`**: Pairs where 20d correlation flipped sign or shifted by `>= 0.35` vs 90d baseline (e.g., `SPY<->TLT` turning positive signals an inflation/rate shock).
- **`hidden_nonlinear_links`**: High `distance_corr` (`>= 0.35`) despite weak `pearson_short` — detects non-linear coupling or vol clustering missed by linear correlation.
- **`tail_down_prob`**: Probability both assets drop into their bottom 15% together (crash coupling).

## Reporting Rules (what makes the output usable)

- **Eight nodes produce 28 edges and most are noise.** With ~250 daily observations the standard error of a correlation is about `1/sqrt(n)` ≈ 0.06, so anything below |ρ| ≈ 0.2 is indistinguishable from zero. Report the coherent block (|ρ| ≥ 0.6) and the anomalies; explicitly tell the user to ignore the thin edges instead of narrating them. State the sample size when quoting a coefficient.
- **The 20d-minus-90d gap is the signal, not the level.** A pair at ρ 0.79 (20d) vs 0.51 (90d) has only recently joined the same block — that is an asset that just stopped diversifying. The reverse gap is decoupling. Always quote both windows side by side.
- **High Pearson with low `vol_spillover` = shared factor, not contagion.** A 0.79 correlation at 0.32 spillover means both legs respond to the same macro driver, so a volatility shock in one does not mechanically transmit into the other. Distinguish this before writing a hedging conclusion.
- **`regime_shift: false` everywhere does not mean nothing changed.** The flag needs a sign flip or a 0.35 move, so slow multi-week re-couplings sail under it. Read the raw short-vs-long gaps yourself and say when a pair is trending toward the threshold.
- **Lead the interpretation with the hidden non-linear links.** These are the cases where the average hedge fails in the tail: gold reading ρ −0.42 to VIX but dCor 0.61 means it is sold in the panic regime, and SPY−TLT at dCor 0.36 means bonds are not a reliable equity hedge. That is more actionable than a ranked list of Pearsons.
- **Skip `rv_ann_pct` for `^VIX`.** A volatility index's realized vol lands in the hundreds of percent and corrupts any ranking; it is a regime input, not a tradable asset.
- **Translate before concluding.** Numbers first, then a short plain-language block (what the coupling means for a portfolio), then the practical read — same rule as the options skill's reporting section.
- For a visual deliverable, follow the `chart-dashboard` reference inside the `alpaca-options-quant` skill: same SVG→PNG pipeline, same XML-escaping pitfalls (ticker pairs contain `<->`, which must be escaped).
