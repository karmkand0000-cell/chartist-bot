# Intraday backtest: OLD scanner vs engine_v2

Generated: 2026-12-07 12:54 IST | Din: 41 (2026-10-07 .. 2026-12-07) | Stocks: 236 | Evaluations: 1219176

## Overall (net of costs)

| Variant | Calls | Trig | Win% (T1) | T2% | SL% | Cost% | SqOff% | Avg R | Avg R net | Total net % | Avg net % | Avg net % (50% T1) | PF | Max loss streak | Calls/day |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| OLD | 295 | 295 | 7.5 | 0.7 | 14.6 | 0 | 84.7 | 0.062 | 0.009 | +10.264 | +0.035 | +0.031 | 1.07 | 8 | 7.2 |
| V2 | 42 | 41 | 26.8 | 12.2 | 36.6 | 2.4 | 48.8 | -0.033 | -0.123 | -4.417 | -0.108 | -0.124 | 0.73 | 9 | 1.02 |
| V2_LONG_ONLY | 42 | 41 | 26.8 | 12.2 | 36.6 | 2.4 | 48.8 | -0.033 | -0.123 | -4.417 | -0.108 | -0.124 | 0.73 | 9 | 1.02 |
| V2_NO_RS | 49 | 47 | 25.5 | 10.6 | 34 | 2.1 | 53.2 | 0.021 | -0.068 | -1.787 | -0.038 | -0.058 | 0.89 | 7 | 1.2 |
| V2_NO_FIRSTCANDLE | 45 | 43 | 25.6 | 11.6 | 39.5 | 2.3 | 46.5 | -0.082 | -0.171 | -6.641 | -0.154 | -0.168 | 0.64 | 9 | 1.1 |
| V2_GRADE_B | 177 | 169 | 24.3 | 14.8 | 36.7 | 3 | 45.6 | 0.032 | -0.064 | -11.314 | -0.067 | -0.091 | 0.84 | 8 | 4.32 |

## Verdict

- **OLD**: 295 trades, avg +0.035%/trade net, PF 1.07, win (T1) 7.5% — kharche ke baad halka faayda, edge kamzor hai.
- **V2**: 41 trades, avg -0.108%/trade net, PF 0.73, win (T1) 26.8% — kharche ke baad nuksaan mein — is roop mein live ke laayak nahi. OLD se kamzor (kul net -14.68% kam; OLD avg +0.035%/trade).
- **V2_LONG_ONLY**: 41 trades, avg -0.108%/trade net, PF 0.73, win (T1) 26.8% — kharche ke baad nuksaan mein — is roop mein live ke laayak nahi. OLD se kamzor (kul net -14.68% kam; OLD avg +0.035%/trade).
- **V2_NO_RS**: 47 trades, avg -0.038%/trade net, PF 0.89, win (T1) 25.5% — kharche ke baad nuksaan mein — is roop mein live ke laayak nahi. OLD se kamzor (kul net -12.05% kam; OLD avg +0.035%/trade).
- **V2_NO_FIRSTCANDLE**: 43 trades, avg -0.154%/trade net, PF 0.64, win (T1) 25.6% — kharche ke baad nuksaan mein — is roop mein live ke laayak nahi. OLD se kamzor (kul net -16.91% kam; OLD avg +0.035%/trade).
- **V2_GRADE_B**: 169 trades, avg -0.067%/trade net, PF 0.84, win (T1) 24.3% — kharche ke baad nuksaan mein — is roop mein live ke laayak nahi. OLD se kamzor (kul net -21.58% kam; OLD avg +0.035%/trade).

**Sabse achha (>=30 trades wale mein, avg net %/trade se): OLD**

## BUY vs SELL

| Variant | Calls | Trig | Win% (T1) | T2% | SL% | Cost% | SqOff% | Avg R | Avg R net | Total net % | Avg net % | Avg net % (50% T1) | PF | Max loss streak | Calls/day |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| OLD BUY | 190 | 190 | 6.3 | 1.1 | 15.8 | 0 | 83.2 | 0.011 | -0.041 | -6.491 | -0.034 | -0.039 | 0.93 | 6 | 4.63 |
| OLD SELL | 105 | 105 | 9.5 | 0 | 12.4 | 0 | 87.6 | 0.153 | 0.099 | +16.755 | +0.160 | +0.158 | 1.41 | 9 | 2.56 |
| V2 BUY | 42 | 41 | 26.8 | 12.2 | 36.6 | 2.4 | 48.8 | -0.033 | -0.123 | -4.417 | -0.108 | -0.124 | 0.73 | 9 | 1.02 |
| V2 SELL | 0 | 0 | - | - | - | - | - | - | - | +0.000 | - | - | - | 0 | 0 |
| V2_LONG_ONLY BUY | 42 | 41 | 26.8 | 12.2 | 36.6 | 2.4 | 48.8 | -0.033 | -0.123 | -4.417 | -0.108 | -0.124 | 0.73 | 9 | 1.02 |
| V2_LONG_ONLY SELL | 0 | 0 | - | - | - | - | - | - | - | +0.000 | - | - | - | 0 | 0 |
| V2_NO_RS BUY | 49 | 47 | 25.5 | 10.6 | 34 | 2.1 | 53.2 | 0.021 | -0.068 | -1.787 | -0.038 | -0.058 | 0.89 | 7 | 1.2 |
| V2_NO_RS SELL | 0 | 0 | - | - | - | - | - | - | - | +0.000 | - | - | - | 0 | 0 |
| V2_NO_FIRSTCANDLE BUY | 45 | 43 | 25.6 | 11.6 | 39.5 | 2.3 | 46.5 | -0.082 | -0.171 | -6.641 | -0.154 | -0.168 | 0.64 | 9 | 1.1 |
| V2_NO_FIRSTCANDLE SELL | 0 | 0 | - | - | - | - | - | - | - | +0.000 | - | - | - | 0 | 0 |
| V2_GRADE_B BUY | 131 | 127 | 26.8 | 15.7 | 40.2 | 3.1 | 40.9 | 0.01 | -0.09 | -13.385 | -0.105 | -0.129 | 0.77 | 8 | 3.2 |
| V2_GRADE_B SELL | 46 | 42 | 16.7 | 11.9 | 26.2 | 2.4 | 59.5 | 0.099 | 0.015 | +2.071 | +0.049 | +0.024 | 1.17 | 4 | 1.12 |

## Segment-wise

| Variant | Calls | Trig | Win% (T1) | T2% | SL% | Cost% | SqOff% | Avg R | Avg R net | Total net % | Avg net % | Avg net % (50% T1) | PF | Max loss streak | Calls/day |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| OLD STOCK | 131 | 131 | 3.8 | 0 | 9.9 | 0 | 90.1 | 0.033 | -0.049 | -7.758 | -0.059 | -0.044 | 0.85 | 6 | 3.2 |
| OLD STOCK_FUT | 164 | 164 | 10.4 | 1.2 | 18.3 | 0 | 80.5 | 0.085 | 0.055 | +18.022 | +0.110 | +0.091 | 1.21 | 8 | 4 |
| V2 STOCK | 13 | 13 | 30.8 | 23.1 | 38.5 | 0 | 38.5 | 0.079 | -0.081 | -0.711 | -0.055 | -0.102 | 0.87 | 5 | 0.32 |
| V2 STOCK_FUT | 29 | 28 | 25 | 7.1 | 35.7 | 3.6 | 53.6 | -0.084 | -0.143 | -3.705 | -0.132 | -0.134 | 0.66 | 8 | 0.71 |
| V2_LONG_ONLY STOCK | 13 | 13 | 30.8 | 23.1 | 38.5 | 0 | 38.5 | 0.079 | -0.081 | -0.711 | -0.055 | -0.102 | 0.87 | 5 | 0.32 |
| V2_LONG_ONLY STOCK_FUT | 29 | 28 | 25 | 7.1 | 35.7 | 3.6 | 53.6 | -0.084 | -0.143 | -3.705 | -0.132 | -0.134 | 0.66 | 8 | 0.71 |
| V2_NO_RS STOCK | 14 | 14 | 28.6 | 21.4 | 35.7 | 0 | 42.9 | 0.057 | -0.104 | -0.975 | -0.070 | -0.114 | 0.83 | 5 | 0.34 |
| V2_NO_RS STOCK_FUT | 35 | 33 | 24.2 | 6.1 | 33.3 | 3 | 57.6 | 0.006 | -0.052 | -0.812 | -0.025 | -0.035 | 0.93 | 6 | 0.85 |
| V2_NO_FIRSTCANDLE STOCK | 15 | 14 | 28.6 | 21.4 | 42.9 | 0 | 35.7 | 0.002 | -0.156 | -1.718 | -0.123 | -0.167 | 0.73 | 5 | 0.37 |
| V2_NO_FIRSTCANDLE STOCK_FUT | 30 | 29 | 24.1 | 6.9 | 37.9 | 3.4 | 51.7 | -0.122 | -0.179 | -4.923 | -0.170 | -0.169 | 0.59 | 8 | 0.73 |
| V2_GRADE_B STOCK | 70 | 65 | 23.1 | 15.4 | 40 | 1.5 | 43.1 | -0.024 | -0.183 | -10.001 | -0.154 | -0.190 | 0.65 | 11 | 1.71 |
| V2_GRADE_B STOCK_FUT | 107 | 104 | 25 | 14.4 | 34.6 | 3.8 | 47.1 | 0.068 | 0.01 | -1.313 | -0.013 | -0.029 | 0.97 | 6 | 2.61 |

## Candidates aur filters

| Variant | Candidates (caps se pehle) | Corr filter se skip | Calls |
|---|---|---|---|
| OLD | 1040 | 13 | 295 |
| V2 | 63 | 0 | 42 |
| V2_LONG_ONLY | 63 | 0 | 42 |
| V2_NO_RS | 92 | 1 | 49 |
| V2_NO_FIRSTCANDLE | 68 | 0 | 45 |
| V2_GRADE_B | 690 | 14 | 177 |

Top reject wajah (har variant):

- OLD: score kam / signal nahi (197785); volume kam (1992); ADX # < # (857); RSI # zone ke bahar (493); 1-hour trend saath nahi (345)
- V2: daily verdict ulta (46566); setup nahi (43895); daily structure ulta (24901); grade D (21801); weekly trend ulta (15401)
- V2_LONG_ONLY: SELL band hai (65765); setup nahi (43895); daily verdict ulta (25742); daily structure ulta (17908); # ke baad nayi call nahi (9661)
- V2_NO_RS: daily verdict ulta (46566); setup nahi (43895); grade D (31595); daily structure ulta (24901); weekly trend ulta (15401)
- V2_NO_FIRSTCANDLE: daily verdict ulta (49796); setup nahi (47062); daily structure ulta (26987); grade D (23399); weekly trend ulta (16692)
- V2_GRADE_B: daily verdict ulta (46566); setup nahi (43895); daily structure ulta (24901); grade D (21801); weekly trend ulta (15401)

## Assumptions

- Round-trip kharcha: STOCK_FUT 0.05%, STOCK 0.12% (har trade se ghataya).
- Win% = triggered trades mein T1 hit. SL/Cost/SqOff/T2 % bhi triggered trades par.
- Exit poori quantity pehle terminal event par (SL / cost / T2 / 15:15 square-off); '50% T1' column: aadha T1 par book.
- Fill = level price (gap slippage nahi gina). Candle ke andar SL pehle (conservative).
- Caps sab variants par same: 3/scan, 12/din, 4/segment/din, 2/segment/scan, correlation >= 0.7 skip.
- OLD ko 10 session ka 15-min data (live jaisa), engine_v2 ko 20; pehle itne din warm-up.
- Yahoo 15-min data sirf 60 din ka hota hai: sample chhota hai, faisla trend dekh kar.
- Poori list: backtest/intraday_bt.py ke upar ASSUMPTIONS.
