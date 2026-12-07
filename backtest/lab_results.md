# Strategy Lab: zyada target, kam SL (kharche ke baad)

Generated: 2026-12-07 07:47 | Split: daily: TEST from 2021-01-01 00:00:00

Target% = target / profitable native exit; SL% = stop loss; TEST = unseen data (params sirf TRAIN par chune).

## A. 'Zyada target, kam SL' view (SL wale exits; TRAIN par profitable exits mein sabse zyada target-minus-SL)

| TF | Strategy | Side | Exit (TRAIN par chuna) | Nifty regime | Cost | TRAIN trades | TRAIN target% | TRAIN SL% | TRAIN avg net % | TEST trades | TEST target% | TEST SL% | TEST profitable% | TEST avg net % | TEST PF |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| daily | BBLOW | LONG | tgt0.5ATR/SL3.0ATR/time10 | on | fut | 1846 | 84.0 | 7.3 | +0.294 | 2108 | 82.7 | 5.6 | 83.3 | +0.426 | 1.48 |
| daily | BBLOW | LONG | tgt0.5ATR/SL3.0ATR/time10 | off | fut | 2335 | 84.2 | 7.4 | +0.302 | 2609 | 82.0 | 6.4 | 82.5 | +0.320 | 1.32 |
| daily | RSI2X | LONG | tgt0.5ATR/SL3.0ATR/time10 | on | fut | 3529 | 82.8 | 7.1 | +0.283 | 3830 | 81.5 | 6.3 | 82.2 | +0.321 | 1.33 |
| daily | RSI2X | LONG | tgt0.5ATR/SL3.0ATR/time10 | off | fut | 4276 | 82.7 | 7.1 | +0.287 | 4616 | 81.5 | 6.6 | 82.1 | +0.275 | 1.27 |
| daily | RSI2 | LONG | tgt0.5ATR/SL3.0ATR/time10 | on | fut | 6065 | 82.3 | 7.4 | +0.223 | 6397 | 81.4 | 6.7 | 81.9 | +0.242 | 1.24 |
| daily | BBLOW | LONG | tgt1.0ATR/SL3.0ATR/time10 | on | cash | 1846 | 65.4 | 10.5 | +0.327 | 2108 | 67.8 | 7.4 | 72.0 | +0.822 | 1.6 |
| daily | BBLOW | LONG | tgt1.0ATR/SL3.0ATR/time10 | off | cash | 2335 | 66.1 | 10.6 | +0.382 | 2609 | 66.5 | 8.7 | 70.4 | +0.625 | 1.41 |
| daily | RSI2 | LONG | tgt1.0ATR/SL3.0ATR/time10 | on | cash | 6065 | 64.6 | 10.3 | +0.302 | 6397 | 64.8 | 9.1 | 68.9 | +0.407 | 1.26 |
| daily | RSI2X | LONG | tgt1.0ATR/SL3.0ATR/time10 | off | cash | 4276 | 64.8 | 10.5 | +0.362 | 4616 | 64.2 | 9.3 | 68.3 | +0.389 | 1.24 |
| daily | DOWN3 | LONG | tgtSMA20/SL3.0ATR/max10 | on | cash | 6709 | 35.9 | 9.7 | +0.330 | 6924 | 35.4 | 9.9 | 60.3 | +0.528 | 1.3 |
| daily | IBS | LONG | tgtSMA20/SL3.0ATR/max10 | on | fut | 10579 | 25.5 | 10.6 | +0.400 | 11585 | 25.0 | 11.5 | 59.4 | +0.529 | 1.27 |
| daily | RSI2 | LONG | tgt0.5ATR/SL3.0ATR/time10 | off | fut | 7277 | 82.1 | 7.3 | +0.220 | 7661 | 81.1 | 7.3 | 81.6 | +0.167 | 1.15 |
| daily | DOWN3 | LONG | tgt0.5ATR/SL3.0ATR/time10 | on | fut | 6709 | 82.2 | 6.8 | +0.237 | 6924 | 80.8 | 6.9 | 81.2 | +0.184 | 1.17 |
| daily | DOWN3 | LONG | tgt0.5ATR/SL3.0ATR/time10 | off | fut | 8003 | 82.4 | 6.7 | +0.256 | 8235 | 80.5 | 7.4 | 80.9 | +0.122 | 1.11 |
| daily | RSI2X | LONG | native/SL3.0ATR/max10 | on | cash | 3529 | 65.8 | 7.5 | +0.206 | 3830 | 65.4 | 6.5 | 61.8 | +0.246 | 1.2 |
| daily | RSI2 | LONG | tgt1.0ATR/SL3.0ATR/time10 | off | cash | 7277 | 64.3 | 10.3 | +0.277 | 7661 | 63.8 | 9.9 | 67.7 | +0.257 | 1.15 |
| daily | DOWN3 | LONG | tgtSMA20/SL3.0ATR/max10 | off | cash | 8003 | 36.5 | 9.7 | +0.329 | 8235 | 35.3 | 10.7 | 59.4 | +0.356 | 1.19 |
| daily | IBS | LONG | tgtSMA20/SL3.0ATR/max10 | off | fut | 12611 | 26.2 | 10.4 | +0.441 | 13783 | 25.3 | 11.8 | 58.9 | +0.411 | 1.2 |

## B. Sabse zyada kamai view (TRAIN avg net par exit chuna)

| TF | Strategy | Side | Exit (TRAIN par chuna) | Nifty regime | Cost | TRAIN trades | TRAIN target% | TRAIN SL% | TRAIN avg net % | TEST trades | TEST target% | TEST SL% | TEST profitable% | TEST avg net % | TEST PF |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| daily | BBLOW | LONG | tgt1.5ATR/noSL/time10 | on | cash | 1846 | 50.8 | 0.0 | +0.825 | 2108 | 52.8 | 0.0 | 65.7 | +1.322 | 1.9 |
| daily | BBLOW | LONG | tgt1.5ATR/noSL/time10 | on | fut | 1846 | 50.8 | 0.0 | +0.975 | 2108 | 52.8 | 0.0 | 65.9 | +1.472 | 2.04 |
| daily | BBLOW | LONG | tgt1.5ATR/noSL/time10 | off | cash | 2335 | 50.9 | 0.0 | +0.612 | 2609 | 51.4 | 0.0 | 63.4 | +1.005 | 1.58 |
| daily | BBLOW | LONG | tgt1.5ATR/noSL/time10 | off | fut | 2335 | 50.9 | 0.0 | +0.762 | 2609 | 51.4 | 0.0 | 63.7 | +1.155 | 1.69 |
| daily | RSI2X | LONG | tgt1.5ATR/noSL/time10 | on | cash | 3529 | 49.2 | 0.0 | +0.847 | 3830 | 49.7 | 0.0 | 62.5 | +0.892 | 1.54 |
| daily | RSI2X | LONG | tgt1.5ATR/noSL/time10 | on | fut | 3529 | 49.2 | 0.0 | +0.997 | 3830 | 49.7 | 0.0 | 63.1 | +1.042 | 1.65 |
| daily | RSI2 | LONG | tgt1.5ATR/noSL/time10 | on | cash | 6065 | 48.1 | 0.0 | +0.604 | 6397 | 49.6 | 0.0 | 61.7 | +0.783 | 1.46 |
| daily | RSI2 | LONG | tgt1.5ATR/noSL/time10 | on | fut | 6065 | 48.1 | 0.0 | +0.754 | 6397 | 49.6 | 0.0 | 62.5 | +0.933 | 1.57 |
| daily | RSI2X | LONG | tgt1.5ATR/noSL/time10 | off | cash | 4276 | 49.3 | 0.0 | +0.725 | 4616 | 48.9 | 0.0 | 61.1 | +0.734 | 1.41 |
| daily | RSI2X | LONG | tgt1.5ATR/noSL/time10 | off | fut | 4276 | 49.3 | 0.0 | +0.875 | 4616 | 48.9 | 0.0 | 61.6 | +0.884 | 1.52 |
| daily | RSI2 | LONG | tgt1.5ATR/noSL/time10 | off | cash | 7277 | 48.4 | 0.0 | +0.583 | 7661 | 48.6 | 0.0 | 60.4 | +0.583 | 1.32 |
| daily | RSI2 | LONG | tgt1.5ATR/noSL/time10 | off | fut | 7277 | 48.4 | 0.0 | +0.733 | 7661 | 48.6 | 0.0 | 61.1 | +0.733 | 1.41 |
| daily | DOWN3 | LONG | tgt1.5ATR/noSL/time10 | off | cash | 8003 | 48.1 | 0.0 | +0.509 | 8235 | 47.5 | 0.0 | 59.0 | +0.429 | 1.22 |
| daily | DOWN3 | LONG | tgt1.5ATR/noSL/time10 | off | fut | 8003 | 48.1 | 0.0 | +0.659 | 8235 | 47.5 | 0.0 | 59.7 | +0.579 | 1.31 |
| daily | DOWN3 | LONG | tgtSMA20/noSL/max10 | on | cash | 6709 | 36.2 | 0.0 | +0.532 | 6924 | 35.6 | 0.0 | 61.0 | +0.718 | 1.45 |
| daily | DOWN3 | LONG | tgtSMA20/noSL/max10 | on | fut | 6709 | 36.2 | 0.0 | +0.682 | 6924 | 35.6 | 0.0 | 63.1 | +0.868 | 1.56 |
| daily | IBS | LONG | tgtSMA20/noSL/max10 | off | cash | 12611 | 26.4 | 0.0 | +0.453 | 13783 | 25.5 | 0.0 | 57.5 | +0.461 | 1.24 |
| daily | IBS | LONG | tgtSMA20/noSL/max10 | off | fut | 12611 | 26.4 | 0.0 | +0.603 | 13783 | 25.5 | 0.0 | 59.7 | +0.611 | 1.33 |
| daily | IBS | LONG | tgtSMA20/noSL/max10 | on | cash | 10579 | 25.7 | 0.0 | +0.436 | 11585 | 25.1 | 0.0 | 58.0 | +0.596 | 1.33 |
| daily | IBS | LONG | tgtSMA20/noSL/max10 | on | fut | 10579 | 25.7 | 0.0 | +0.586 | 11585 | 25.1 | 0.0 | 60.3 | +0.746 | 1.43 |
| daily | RSI2X | SHORT | tgt0.5ATR/noSL/time3 | on | cash | 1141 | 62.7 | 0.0 | -0.300 | 926 | 66.2 | 0.0 | 67.8 | -0.181 | 0.84 |
| daily | RSI2X | SHORT | tgt0.5ATR/noSL/time3 | on | fut | 1141 | 62.7 | 0.0 | -0.150 | 926 | 66.2 | 0.0 | 68.6 | -0.031 | 0.97 |
| daily | RSI2 | SHORT | tgt0.5ATR/noSL/time3 | on | cash | 1794 | 60.4 | 0.0 | -0.533 | 1612 | 64.4 | 0.0 | 67.3 | -0.235 | 0.8 |
| daily | RSI2 | SHORT | tgt0.5ATR/noSL/time3 | on | fut | 1794 | 60.4 | 0.0 | -0.383 | 1612 | 64.4 | 0.0 | 67.9 | -0.085 | 0.92 |
| daily | IBS | SHORT | tgt0.5ATR/noSL/time3 | on | cash | 2832 | 61.5 | 0.0 | -0.154 | 2925 | 63.2 | 0.0 | 66.0 | -0.320 | 0.74 |
| daily | IBS | SHORT | tgt0.5ATR/noSL/time3 | on | fut | 2832 | 61.5 | 0.0 | -0.004 | 2925 | 63.2 | 0.0 | 66.8 | -0.170 | 0.86 |
| daily | BBLOW | SHORT | tgt1.0ATR/noSL/time10 | on | cash | 628 | 60.8 | 0.0 | +0.177 | 539 | 60.5 | 0.0 | 62.7 | -0.774 | 0.7 |
| daily | BBLOW | SHORT | tgt1.0ATR/noSL/time10 | on | fut | 628 | 60.8 | 0.0 | +0.327 | 539 | 60.5 | 0.0 | 63.1 | -0.624 | 0.75 |
| daily | HIGH52 | LONG | tgt1.5ATR/noSL/time10 | on | cash | 1901 | 51.4 | 0.0 | +0.156 | 2386 | 51.0 | 0.0 | 59.8 | +0.228 | 1.11 |
| daily | HIGH52 | LONG | tgt1.5ATR/noSL/time10 | on | fut | 1901 | 51.4 | 0.0 | +0.306 | 2386 | 51.0 | 0.0 | 60.1 | +0.378 | 1.18 |
| daily | RSI2X | SHORT | tgt1.0ATR/noSL/time3 | off | cash | 2971 | 35.7 | 0.0 | -0.234 | 2169 | 35.7 | 0.0 | 53.4 | -0.221 | 0.84 |
| daily | RSI2X | SHORT | tgt1.0ATR/noSL/time3 | off | fut | 2971 | 35.7 | 0.0 | -0.084 | 2169 | 35.7 | 0.0 | 55.1 | -0.071 | 0.95 |
| daily | DOWN3 | SHORT | tgt1.0ATR/SL1.0ATR/time3 | on | cash | 1961 | 29.0 | 33.3 | -0.270 | 1809 | 32.2 | 32.4 | 48.6 | -0.234 | 0.83 |
| daily | DOWN3 | SHORT | tgt1.0ATR/SL1.0ATR/time3 | on | fut | 1961 | 29.0 | 33.3 | -0.120 | 1809 | 32.2 | 32.4 | 49.8 | -0.084 | 0.94 |
| daily | RSI2 | SHORT | tgt1.5ATR/SL1.0ATR/time5 | off | cash | 4773 | 23.6 | 45.0 | -0.316 | 3600 | 24.4 | 46.7 | 41.9 | -0.349 | 0.79 |
| daily | RSI2 | SHORT | tgt1.5ATR/SL1.0ATR/time5 | off | fut | 4773 | 23.6 | 45.0 | -0.166 | 3600 | 24.4 | 46.7 | 42.9 | -0.199 | 0.87 |
| daily | BBLOW | SHORT | tgt1.5ATR/noSL/time3 | off | cash | 1816 | 21.0 | 0.0 | +0.079 | 1246 | 19.3 | 0.0 | 51.6 | -0.267 | 0.83 |
| daily | BBLOW | SHORT | tgt1.5ATR/noSL/time3 | off | fut | 1816 | 21.0 | 0.0 | +0.229 | 1246 | 19.3 | 0.0 | 53.2 | -0.117 | 0.92 |
| daily | DOWN3 | SHORT | tgt1.5ATR/SL1.0ATR/time3 | off | cash | 5019 | 14.1 | 33.8 | -0.186 | 3911 | 15.8 | 31.9 | 45.9 | -0.198 | 0.85 |
| daily | DOWN3 | SHORT | tgt1.5ATR/SL1.0ATR/time3 | off | fut | 5019 | 14.1 | 33.8 | -0.036 | 3911 | 15.8 | 31.9 | 47.5 | -0.048 | 0.96 |

## Verdict

- **Best 'zyada target, kam SL' (TEST mein bhi profitable):** daily BBLOW LONG, exit tgt0.5ATR/SL3.0ATR/time10, regime on, cost fut — TEST: 2108 trades, target 82.7%, SL 5.6%, avg net +0.426%/trade, PF 1.48. Saal-dar-saal: {2021: 0.871, 2022: 0.064, 2023: 0.376, 2024: 0.276, 2025: 0.311, 2026: -0.051}
- **Hourly (intraday/BTST) mein best:** koi profitable nahi bacha.
- **TEST mein fail (kharche ke baad nuksaan):** BBLOW SHORT, DOWN3 SHORT, HIGH20 SHORT, HIGH52 SHORT, IBS SHORT, RSI2 SHORT, RSI2X SHORT
