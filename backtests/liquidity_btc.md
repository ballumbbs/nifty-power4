# Bitcoin liquidity model (FVG + stop sweeps), 1-min candles

Data: Binance BTCUSDT archive (data.binance.vision), 460,800 candles, 01 Feb 2026 to 18 Dec 2026. TRAIN = before 13 Sep 2026, TEST = after (never used to pick groups).
A setup WINS only if its target is hit before its stop (1:1) within 60 min. Time-outs count as losses. R is after 0.1% round-trip fees.

**100,646 setups found. 0 groups passed ≥75% in both train and test (min 100 train / 30 test samples, and profitable after fees).**

## All setups, no filter

| Setup | Count | Win % | Avg R after fees |
|---|---|---|---|
| FVG | 87,919 | 48% | -21.16 |
| SWEEP | 12,727 | 51% | -2.71 |

## Approved groups (these send Telegram alerts)

None. No group reached 75% in both periods, so the live bot will stay silent.

## Highest win rates overall (150+ samples), for reference

| Group | All n | All win | Train win | Test win | Test avg R |
|---|---|---|---|---|---|
| SWEEP · with-trend · vol<2x · any · europe | 177 | 63% | 66% | 58% | -2.78 |
| SWEEP · with-trend · any · small · europe | 192 | 61% | 62% | 57% | -2.70 |
| SWEEP · with-trend · vol<2x · medium · any | 175 | 59% | 60% | 56% | -2.00 |
| SWEEP · with-trend · any · any · europe | 277 | 58% | 59% | 55% | -2.68 |
| FVG · against-trend · vol4x+ · medium · us | 367 | 57% | 57% | 56% | -3.66 |
| FVG · against-trend · vol4x+ · medium · asia | 391 | 56% | 54% | 63% | -4.59 |
| FVG · any · vol4x+ · medium · asia | 579 | 56% | 55% | 61% | -5.96 |
| FVG · against-trend · vol4x+ · medium · any | 915 | 56% | 55% | 60% | -4.19 |
| SWEEP · any · any · large · asia | 206 | 56% | 52% | 64% | -1.21 |
| SWEEP · with-trend · any · medium · any | 307 | 56% | 56% | 55% | -1.88 |
| FVG · with-trend · vol4x+ · medium · asia | 188 | 55% | 55% | 56% | -8.61 |
| SWEEP · against-trend · any · large · asia | 187 | 55% | 51% | 64% | -1.21 |
| FVG · any · vol4x+ · medium · any | 1389 | 55% | 54% | 57% | -5.49 |
| SWEEP · against-trend · vol2-4x · large · any | 204 | 55% | 56% | 52% | -1.63 |
| SWEEP · any · vol2-4x · large · any | 218 | 55% | 56% | 52% | -1.60 |
| FVG · against-trend · vol4x+ · any · us | 1240 | 55% | 55% | 53% | -11.05 |
| SWEEP · any · vol<2x · medium · us | 686 | 55% | 52% | 60% | -2.09 |
| FVG · against-trend · vol4x+ · large · us | 569 | 55% | 56% | 51% | -3.06 |
| FVG · with-trend · vol4x+ · any · europe | 280 | 54% | 54% | 55% | -10.20 |
| FVG · any · vol4x+ · medium · us | 539 | 54% | 54% | 54% | -4.71 |
| FVG · with-trend · vol4x+ · small · asia | 179 | 54% | 55% | 52% | -23.07 |
| SWEEP · with-trend · vol<2x · any · any | 971 | 54% | 53% | 58% | -2.67 |
| SWEEP · against-trend · any · large · europe | 152 | 54% | 53% | 56% | -1.01 |
| FVG · any · vol4x+ · medium · europe | 271 | 54% | 53% | 57% | -6.22 |
| FVG · any · vol4x+ · large · us | 717 | 54% | 55% | 50% | -3.56 |

Not financial advice. A pattern that won in the past can stop winning.
