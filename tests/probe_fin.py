import yfinance as yf
for t in ["NIFTY_FIN_SERVICE.NS", "^CNXFIN", "^NIFTYFIN", "^CNXFINANCE", "NIFTYFIN.NS", "^NSEFIN"]:
    for p, i in (("5d", "15m"), ("1mo", "1d")):
        try:
            d = yf.download(t, period=p, interval=i, progress=False, auto_adjust=False)
            print(t, i, len(d), (round(float(d["Close"].iloc[-1].squeeze()), 2), str(d.index[-1])) if len(d) else "")
        except Exception as e: print(t, i, "ERR", e)
