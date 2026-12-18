# Bitcoin liquidity model v2 (15-min, 1:2 reward:risk)

Data: Binance BTCUSDT 15-min, 92,256 candles, 01 May 2024 to 18 Dec 2026. TRAIN before 04 Mar 2026, TEST after.
WIN = 2R target before stop within 12 h. R after 0.1% fees. Break-even win rate at 1:2 is about 34%.

## All setups, no filter

| Setup | Trades | Win % | Avg R | Total R |
|---|---|---|---|---|
| FVG-CONT | 12902 | 37% | -0.48 | -6152.1 |
| SWEEP-CONFIRM | 239 | 18% | -0.08 | -18.2 |

## Groups with ≥60% wins in BOTH periods (0)

None.

## Most reliable profitable groups (avg R > +0.15 in both periods)

| Group (setup · level · trend · session · volume · stop size) | Trades | Train win / avg R | Test win / avg R |
|---|---|---|---|
| FVG-CONT · - · any · any · vol3x+ · stop0.4-1% | 422 | 42% / +0.23 | 40% / +0.23 |
| FVG-CONT · any · any · any · vol3x+ · stop0.4-1% | 422 | 42% / +0.23 | 40% / +0.23 |
| FVG-CONT · - · with-1h-trend · any · vol3x+ · stop0.4-1% | 285 | 43% / +0.23 | 41% / +0.24 |
| FVG-CONT · any · with-1h-trend · any · vol3x+ · stop0.4-1% | 285 | 43% / +0.23 | 41% / +0.24 |
| FVG-CONT · - · with-1h-trend · ny-open · any · stop0.4-1% | 236 | 46% / +0.28 | 42% / +0.26 |
| FVG-CONT · any · with-1h-trend · ny-open · any · stop0.4-1% | 236 | 46% / +0.28 | 42% / +0.26 |
| FVG-CONT · - · with-1h-trend · any · vol3x+ · any | 624 | 45% / +0.18 | 42% / +0.21 |
| FVG-CONT · any · with-1h-trend · any · vol3x+ · any | 624 | 45% / +0.18 | 42% / +0.21 |
| FVG-CONT · - · with-1h-trend · ny-open · vol3x+ · stop0.4-1% | 88 | 48% / +0.34 | 42% / +0.38 |
| FVG-CONT · any · with-1h-trend · ny-open · vol3x+ · stop0.4-1% | 88 | 48% / +0.34 | 42% / +0.38 |
| FVG-CONT · - · any · asia · vol3x+ · any | 235 | 46% / +0.23 | 45% / +0.20 |
| FVG-CONT · any · any · asia · vol3x+ · any | 235 | 46% / +0.23 | 45% / +0.20 |
| FVG-CONT · - · with-1h-trend · asia · vol3x+ · any | 159 | 47% / +0.24 | 48% / +0.24 |
| FVG-CONT · any · with-1h-trend · asia · vol3x+ · any | 159 | 47% / +0.24 | 48% / +0.24 |
| FVG-CONT · - · with-1h-trend · ny-open · vol1.5-3x · stop0.4-1% | 92 | 47% / +0.31 | 47% / +0.39 |
| FVG-CONT · any · with-1h-trend · ny-open · vol1.5-3x · stop0.4-1% | 92 | 47% / +0.31 | 47% / +0.39 |
| FVG-CONT · - · any · asia · vol3x+ · stop0.4-1% | 99 | 44% / +0.34 | 46% / +0.29 |
| FVG-CONT · any · any · asia · vol3x+ · stop0.4-1% | 99 | 44% / +0.34 | 46% / +0.29 |
| FVG-CONT · - · any · ny-open · vol3x+ · stop0.4-1% | 135 | 45% / +0.24 | 40% / +0.23 |
| FVG-CONT · any · any · ny-open · vol3x+ · stop0.4-1% | 135 | 45% / +0.24 | 40% / +0.23 |

Many groups are tested, so a few look good by luck; the TEST columns are the honest ones. Not financial advice.
