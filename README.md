# Telegram Market Update Bot

Ye bot har trading day (Mon–Fri) par apne-aap 3 update banata hai aur aapke saare Telegram channels par post karta hai:

### 🔥 Hot Calls: live, koi fixed time nahi
Market khulte hi scanner lagatar chalta hai. Jaise hi kisi segment mein hot setup banta hai, **call usi waqt** channels par chali jaati hai.
- Har 15-min candle close hone ke ~2 min baad saare segments scan hote hain. Index options (Nifty, Bank Nifty, Sensex) har 5 minute par 5-min chart par bhi scan hote hain
- Har call ko bot track karta hai. Entry trigger, 🎯 Target 1, 🎯🎯 Target 2, ❌ SL ya ⏹ exit hote hi **usi call ke message par reply** mein update jaata hai
- Target 1 ke baad SL apne-aap cost par shift maana jaata hai
- Intraday calls ka square-off: equity/F&O 3:15 PM, currency 4:45 PM, MCX 11:15 PM
- 3:15 PM par ek baar Swing/BTST scan (swing calls 7 din tak track hoti hain)
- Ek instrument ki din mein ek hi call jaati hai. Din mein max 12 calls, ek segment se max 4

| Segment | Naye calls kab tak |
|---|---|
| Nifty/Bank Nifty options, Stocks, Stock futures | 9:31 AM – 2:45 PM |
| Currency | 9:31 AM – 4:15 PM |
| MCX commodity | 9:31 AM – 10:45 PM |

### 📰 Market updates (fixed time)
| Time (IST) | Update |
|---|---|
| 9:05 AM | Morning: global cues, commodities, news |
| 12:30 PM | Midday: indices, gainers/losers |
| 3:45 PM | Closing bell |

**Segments:** Nifty, Bank Nifty & Sensex options (CE/PE, strike, expiry — Sensex ki weekly expiry Thursday) • Stocks cash (Nifty 200 ke non-F&O + Nifty 50) • Stock futures (NSE ke saare ~170 F&O stocks) • MCX (Gold, Silver, Crude, Natural Gas, Copper) • ~~Currency~~ (band hai — `calls.py` mein `DISABLED_SEGMENTS`)

Ye bot GitHub Actions par chalta hai, isliye aapka computer band ho tab bhi post karta hai. Sab kuch free hai.

---

## Setup (lagbhag 15 minute)

### Step 1: Bot banao
1. Telegram par **@BotFather** kholo → `/newbot`
2. Naam aur username do → jo **token** mile use sambhal kar rakho (kisi ke saath share mat karna)

### Step 2: Bot ko channels mein admin banao
Har us channel ke liye jahan post karna hai:
- Channel → Administrators → Add Admin → apna bot search karo → sirf **"Post Messages"** permission do

Channel ID:
- Public channel: `@channel_username`
- Private channel: `-100…` wala number (channel ka koi post @userinfobot ko forward karke pata chalta hai)

### Step 3: GitHub par repo banao
1. github.com → **New repository** → naam jaise `market-bot` → **Public** rakho
   (Live scanner roz ~14 ghante chalta hai. Public repo mein GitHub Actions free aur unlimited hai, private mein sirf 2000 min/mahina milta hai. Token aur channel IDs secrets mein rehte hain, wo public nahi hote.)
2. Is folder ki saari files upload karo, `.github/workflows/market-updates.yml` bhi (ye folder hidden hota hai, dhyan se upload karna)

### Step 4: Secrets daalo
Repo → **Settings → Secrets and variables → Actions**

**Secrets** tab → *New repository secret*:
| Naam | Value |
|---|---|
| `TELEGRAM_BOT_TOKEN` | BotFather wala token |
| `CHANNEL_IDS` | Comma se alag channels, jaise `@channel1,@channel2,-1001234567890` |
| `GEMINI_API_KEY` | *(optional)* aistudio.google.com se free key. Isse har post mein 3–4 line ka Hinglish AI summary judta hai |

**Variables** tab → *New repository variable* (optional):
| Naam | Value |
|---|---|
| `BRAND_NAME` | Post ke upar ka naam, jaise `Madhuri Investment` |
| `FOOTER_TEXT` | Neeche ki line, jaise `Join karein: @mychannel` |
| `REGISTRATION_TEXT` | Calls post ke neeche, jaise `SEBI RA Reg. No: INH000XXXXXX` |
| `MAX_CALLS_PER_DAY` | Din mein max calls (default `12`) |
| `MAX_PER_SEGMENT_DAY` | Ek segment se din mein max (default `4`) |
| `MAX_PER_SCAN` | Ek scan mein max nayi calls (default `3`) |
| `DRY_RUN` | `1` = calls sirf log mein, Telegram par nahi (testing ke liye) |
| `HOT_SCORE` | Hot call ka minimum score 0–100 (default `75`; badhaoge to calls kam par strong) |
| `SEGMENTS` | Kaunse segments: `INDEX_OPT,STOCK,STOCK_FUT,COMMODITY,CURRENCY` (default: sab) |
| `MCX_PREMIUM` | MCX calibration, jaise `GOLD=0.06,SILVER=0.06` (neeche dekho) |
| `OPTION_SKIP_EXPIRY_DAY` | `1` (default) = expiry wale din agli expiry ka option do; `0` = same day expiry |
| `POST_IF_NO_CALLS` | `1` = setup na mile to bhi "aaj koi setup nahi" post karo (default: kuch post nahi) |
| `CALLS_DISCLAIMER` | Calls post ki aakhri line (default: "For study and learning purposes only. Not a SEBI-registered advisor.") |

### Step 5: Live scanner test karo
Variables mein `DRY_RUN` = `1` daalo → Actions → *Live Hot Calls* → **Run workflow**.
Market hours mein log kholo. Har 15 min par `intraday scan ... -> N hot` dikhega aur calls log mein print hongi.
Sab theek lage to `DRY_RUN` ko `0` kar do. Bas, ab bot roz apne-aap chalega.

### Step 6: Market updates test karo
Repo → **Actions** tab → *Market Updates* → **Run workflow**
- `mode`: `closing`
- `dry_run`: `1` (pehli baar, sirf log mein message dikhega)

Log mein message theek dikhe to dobara chalao `dry_run: 0` ke saath. Ab post channels mein aayegi.
Iske baad bot har trading day apne-aap chalega.

---

## Dhyan rakhne wali baatein
- **Holidays**: `holidays.txt` mein NSE holidays (YYYY-MM-DD) daal do. Midday/closing waise bhi holiday par apne-aap skip ho jaate hain, kyunki us din Nifty ka data nahi hota.
- **Timing**: GitHub ka schedule kabhi-kabhi 5–15 minute late chalta hai.
- **Time badalna**: `.github/workflows/market-updates.yml` mein `cron` lines badlo. Time UTC mein hota hai (IST − 5:30).
- **Data**: Yahoo Finance (yfinance) ka free data thoda delayed hota hai. Updates ke liye theek hai.
- **Nifty 50 list**: index mein badlav ho to `bot.py` mein `NIFTY50` list update kar dena.
- **Keep-alive**: har run ke baad `last_run.txt` commit hoti hai, taaki GitHub 60 din baad schedule band na kare.

## Hamesha chalne wala option (GitHub ke bina)
GitHub Actions lambe chalne wale bots ke liye bana nahi hai. Agar GitHub kabhi run rok de, to yahi code kisi bhi free always-on server par chal sakta hai (jaise Oracle Cloud Always Free VM):
```bash
pip install -r requirements.txt
export TELEGRAM_BOT_TOKEN=... CHANNEL_IDS=@channel1,@channel2 BRAND_NAME="Aapka Brand"
RUN_HOURS=0 nohup python live.py > live.log 2>&1 &
```
`RUN_HOURS=0` matlab scanner kabhi band nahi hoga. Raat aur weekend mein khud ruka rahega aur market khulte hi kaam shuru karega.

## Hot call engine (calls.py)

Har instrument ko 0–100 score milta hai:
| Condition | Points |
|---|---|
| Trend: price > EMA20 > EMA50 (BUY) ya ulta (SELL) | 30 |
| 20-candle high ka breakout / low ka breakdown | 25 |
| RSI momentum zone (BUY 55–72, SELL 28–45) | 20 |
| Volume surge (index/currency mein ADX se) | 15 |
| ADX > 25 trend strength | 10 |

`HOT_SCORE` (75) se upar wale hi post hote hain, sabse zyada score pehle. EMA20 se 3 ATR se zyada stretched move skip hota hai.

- **Intraday**: 15-min candles, Entry = CMP, SL = 1.2 ATR, Target 1 = 1R, Target 2 = 2R
- **Swing/BTST**: daily candles, Entry = aaj ke high ke upar / low ke neeche, SL = 1.5 ATR, Target 1 = 1.5R, Target 2 = 3R

**Index options:** strike = ATM (Nifty 50 ke step, Bank Nifty 100), bullish = CE, bearish = PE. Nifty weekly expiry (Tuesday), Bank Nifty monthly (aakhri Tuesday); holiday ho to pichhla trading day.
Premium NSE option chain se lene ki koshish hoti hai. NSE cloud servers ko aksar block karta hai, us case mein call spot levels ke saath jaati hai.

**Stock futures:** levels spot price par hain, futures mein thoda premium/discount hota hai.

**MCX commodity:** MCX ka free data nahi hai, isliye international futures (COMEX/NYMEX) × USDINR se MCX price ka andaza lagta hai.
Ek baar calibrate karo: MCX ka live Gold price ÷ bot ka Gold CMP = ratio. `MCX_PREMIUM` mein `GOLD=0.06` ko `(ratio × 1.06) − 1` kar do. Silver/Crude ke liye bhi same.

**Currency:** spot rate (Yahoo) par levels. NSE currency futures mein kuch paise ka farak ho sakta hai.

**Data note:** Yahoo Finance ka free NSE data thoda delayed ho sakta hai. Intraday calls ke liye "CMP" ko live chart se ek baar zaroor milaana.

## Call dene ki shartein (koi call guess se nahi)
Call tabhi jaati hai jab **saari** shartein poori hon:
1. Score **85–100** (85 se kam kabhi nahi — `HOT_SCORE` variable kam ho tab bhi). Index options ke liye minimum **75**.
2. ADX ≥ 22 aur DI usi disha mein (trend hai, sideways nahi)
3. RSI zone: BUY 52–72, SELL 28–48
4. Volume average se 20% zyada (stocks, futures, MCX)
5. Signal candle mazboot: BUY mein hari aur upar ke 40% mein band; SELL mein ulta
6. 1-hour trend aur daily trend (EMA20) dono saath
7. Nifty ki disha saath (sirf index options; stocks/futures apne chart ke hisaab se)
8. Stop loss kam se kam 1% (ya pichhli 8 candles ka structure, jo zyada door ho); targets 1.5R / 3R

Jo setup reject hota hai, uski wajah Actions log mein `[skip]` line mein dikhti hai.

## Swing calls (trade-call-master engine)
Roz 3:15–3:40 PM ke swing scan ke saath `swing_tcm.py` chalta hai:
- Sirf Nifty 50 **cash stocks**, sirf **BUY**, sirf **grade A+/A** (Trade Quality Score 80+)
- Daily chart par full technical engine (`tcm/ta_pro.py`) + market breadth (Nifty 50 ke % shares 200-DMA ke upar)
- Target 1 kam se kam 1R door hona zaroori; din mein max 2 calls (`TCM_SWING_MAX`)
- Hold 15 trading din tak; entry trigger 3 din mein na toote to call cancel
- Band karna ho to GitHub variable `TCM_SWING=0`

## Target time (koi andaza nahi)
`target_time.py`: har investment call mein target ka samay do aadhar par —
1. **Price data:** share ke pichhle 3 saal mein utni tezi aane mein lage dino ka median
2. **Fundamentals:** munafe ki growth (3Y CAGR aur TTM mein jo kam ho) se, P/E sthir maan kar
Kisi bhi aadhar ka data na mile to call nahi jaati.
