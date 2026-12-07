"""
stock_events ke fixture tests (network nahi chahiye). Chalao:
    python -m unittest tests/test_stock_events.py -v
Fixtures NSE/BSE ke asli JSON shape jaise hain (fields wahi), data banaya hua hai.
"""
import datetime as dt
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import stock_events as SE  # noqa: E402

NOW = dt.datetime(2026, 12, 7, 10, 30, tzinfo=SE.IST)   # Monday

# ---------------- NSE fixtures ----------------
NSE_BULK = {"data": [
    {"_id": "a1", "BD_DT_DATE": "04-Dec-2026", "BD_SYMBOL": "ABCLTD", "BD_SCRIP_NAME": "ABC Limited",
     "BD_CLIENT_NAME": "SBI MUTUAL FUND", "BD_BUY_SELL": "SELL", "BD_QTY_TRD": 2500000,
     "BD_TP_WATP": 412.35, "BD_REMARKS": "-"},
    {"_id": "a2", "BD_DT_DATE": "04-Dec-2026", "BD_SYMBOL": "ABCLTD", "BD_SCRIP_NAME": "ABC Limited",
     "BD_CLIENT_NAME": "GRAVITON RESEARCH CAPITAL LLP", "BD_BUY_SELL": "BUY", "BD_QTY_TRD": 2600000,
     "BD_TP_WATP": 412.10, "BD_REMARKS": "-"},
    {"_id": "a3", "BD_DT_DATE": "04-Dec-2026", "BD_SYMBOL": "ABCLTD", "BD_SCRIP_NAME": "ABC Limited",
     "BD_CLIENT_NAME": "GRAVITON RESEARCH CAPITAL LLP", "BD_BUY_SELL": "SELL", "BD_QTY_TRD": 2600000,
     "BD_TP_WATP": 412.40, "BD_REMARKS": "-"},
    {"_id": "a4", "BD_DT_DATE": "03-Dec-2026", "BD_SYMBOL": "XYZIND", "BD_SCRIP_NAME": "XYZ Industries",
     "BD_CLIENT_NAME": "HDFC LIFE INSURANCE COMPANY LIMITED", "BD_BUY_SELL": "BUY", "BD_QTY_TRD": 1000000,
     "BD_TP_WATP": 950.00, "BD_REMARKS": "-"},
]}
NSE_BLOCK = {"data": [
    {"_id": "b1", "BD_DT_DATE": "05-Dec-2026", "BD_SYMBOL": "XYZIND", "BD_SCRIP_NAME": "XYZ Industries",
     "BD_CLIENT_NAME": "NOMURA INDIA INVESTMENT FUND MOTHER FUND", "BD_BUY_SELL": "BUY",
     "BD_QTY_TRD": 500000, "BD_TP_WATP": 948.50, "BD_REMARKS": "-"},
]}
NSE_ANN_SEBI = [
    {"symbol": "ABCLTD", "desc": "Disclosure under Regulation 30 - Show Cause Notice",
     "dt": "20261205183012", "attchmntFile": "https://nsearchives.nseindia.com/corporate/ABC_05122026.pdf",
     "sm_name": "ABC Limited", "sm_isin": "INE000A01010", "an_dt": "05-Dec-2026 18:30:12",
     "sort_date": "2026-12-05 18:30:12", "seq_id": "101", "smIndustry": "Chemicals",
     "attchmntText": "ABC Limited has informed the Exchange that the Company has received a show cause notice from SEBI under the SEBI Act."},
]
NSE_ANN_ORDER = [
    {"symbol": "ORDCO", "desc": "Bagging/Receiving of orders/contracts",
     "an_dt": "06-Dec-2026 09:12:44", "sort_date": "2026-12-06 09:12:44", "sm_name": "Ord Co Ltd",
     "attchmntText": "Ord Co Ltd has informed the Exchange that the Company has received a Letter of Award worth Rs 1,240 crore from NHAI."},
    {"symbol": "ORDCO", "desc": "Trading Window-xbrl", "an_dt": "06-Dec-2026 11:00:00",
     "sort_date": "2026-12-06 11:00:00", "attchmntText": "Closure of trading window"},
    {"symbol": "ORDCO", "desc": "Updates", "an_dt": "01-Dec-2026 11:00:00",  # 3 din se purana
     "sort_date": "2026-12-01 11:00:00", "attchmntText": "Resignation of CFO"},
]
NSE_EVENTS_RESULTS = [
    {"symbol": "RESCO", "company": "Res Co Limited", "purpose": "Financial Results",
     "bm_desc": "To consider and approve the Unaudited Financial Results for the quarter ended September 30, 2026",
     "date": "08-Dec-2026"},
]
NSE_EVENTS_FAR = [
    {"symbol": "ORDCO", "company": "Ord Co", "purpose": "Financial Results", "bm_desc": "Results",
     "date": "10-Feb-2027"},
]

# ---------------- BSE fixtures ----------------
BSE_ANN = {"Table": [
    {"NEWSID": "x1", "SCRIP_CD": 543210, "XML_NAME": "", "NEWSSUB": "Ord Co Ltd - 543210 - Announcement under Regulation 30 (LODR)-Award of Order / Receipt of Order",
     "DT_TM": "2026-12-06T09:15:03.47", "NEWS_DT": "2026-12-06T09:15:03.47", "CATEGORYNAME": "Company Update",
     "SUBCATNAME": "Award of Order / Receipt of Order", "HEADLINE": "Ord Co bags order worth Rs 1,240 crore",
     "SLONGNAME": "Ord Co Ltd", "ATTACHMENTNAME": "x.pdf"},
], "Table1": [{"ROWCNT": 1}]}
BSE_SCRIPS = [{"SCRIP_CD": "543210", "Scrip_Name": "Ord Co Ltd", "Status": "Active", "GROUP": "A",
               "FACE_VALUE": "2.00", "ISIN_NUMBER": "INE000O01011", "INDUSTRY": "Construction",
               "scrip_id": "ORDCO", "Segment": "Equity"}]
BSE_RESULTS = [{"scrip_Code": "500999", "short_name": "RESCO", "Long_Name": "Res Co Limited",
                "meeting_date": "07 Dec 2026", "URL": "https://www.bseindia.com/..."}]


class FakeNet:
    """URL substring -> fixture. None = fail (403 jaisa)."""

    def __init__(self, routes):
        self.routes = routes
        self.calls = []

    def http(self, source, kind, url, params=None, referer=None, want="json", warm_page="/"):
        self.calls.append(url)
        for k, v in self.routes.items():
            if k in url:
                if v is None:
                    SE.DIAG.append((source, url, 403, "fixture fail"))
                    return 403, None
                sym = (params or {}).get("symbol")
                if callable(v):
                    v = v(params or {})
                return 200, v
        SE.DIAG.append((source, url, 404, "no fixture"))
        return 404, None

    def plain(self, source, url, params=None, headers=None):
        self.calls.append(url)
        return 403, None


def nse_by_symbol(table):
    return lambda p: table.get(p.get("symbol"), [])


class T(unittest.TestCase):
    def setUp(self):
        SE.clear_cache()
        SE.STRICT = False
        SE.LOG = lambda *a: None

    def install(self, routes):
        net = FakeNet(routes)
        SE._http = net.http
        SE._http_plain = net.plain
        return net

    def base_routes(self, **over):
        r = {
            "/api/historical/bulk-deals": NSE_BULK,
            "/api/historical/block-deals": NSE_BLOCK,
            "/api/corporate-announcements": nse_by_symbol({"ABCLTD": NSE_ANN_SEBI, "ORDCO": NSE_ANN_ORDER}),
            "/api/event-calendar": nse_by_symbol({"RESCO": NSE_EVENTS_RESULTS, "ORDCO": NSE_EVENTS_FAR}),
        }
        r.update(over)
        return r

    # 1. results kal -> block
    def test_block_results_tomorrow(self):
        self.install(self.base_routes())
        r = SE.check("RESCO", "BUY", NOW)
        self.assertTrue(r["block"])
        self.assertEqual(r["status"]["events"], "ok")
        self.assertTrue(any("results event risk" in x for x in r["reasons"]), r["reasons"])

    def test_far_results_no_block(self):
        self.install(self.base_routes())
        r = SE.check("ORDCO", "BUY", NOW)
        self.assertFalse(any("event risk" in x for x in r["reasons"]))

    # 2. SEBI show-cause -> BUY block, SELL support
    def test_block_buy_on_sebi_show_cause(self):
        self.install(self.base_routes())
        r = SE.check("ABCLTD", "BUY", NOW)
        self.assertTrue(r["block"])
        self.assertTrue(any("BLOCK" in x and "show-cause" in x for x in r["reasons"]), r["reasons"])

    def test_sell_supported_by_sebi(self):
        self.install(self.base_routes())
        r = SE.check("ABCLTD", "SELL", NOW)
        self.assertFalse(r["block"], r["reasons"])
        # negative ann + SBI MF net SELL -> dono support
        self.assertEqual(r["support"], 2, r["reasons"])

    # 3. order win -> BUY support; purana (3 din se pehle) CFO resignation ignore
    def test_support_buy_on_order_win(self):
        self.install(self.base_routes())
        r = SE.check("ORDCO", "BUY", NOW)
        self.assertFalse(r["block"], r["reasons"])
        self.assertEqual(r["support"], 1, r["reasons"])
        self.assertTrue(any("order win" in x for x in r["reasons"]))

    def test_order_win_blocks_sell(self):
        self.install(self.base_routes())
        r = SE.check("ORDCO", "SELL", NOW)
        self.assertTrue(r["block"])

    # 4. institution net sell -> BUY block; Graviton (prop) ignore
    def test_inst_net_sell_blocks_buy(self):
        self.install(self.base_routes(**{"/api/corporate-announcements": [], "/api/event-calendar": []}))
        r = SE.check("ABCLTD", "BUY", NOW, avg_value=50e7)
        self.assertTrue(r["block"])
        self.assertTrue(any("SBI MF net SELL" in x for x in r["reasons"]), r["reasons"])
        self.assertFalse(any("GRAVITON" in x.upper() for x in r["reasons"] if "inst" in x))
        self.assertTrue(r["detail"]["deals"].get("large"))

    def test_inst_net_buy_supports_buy(self):
        self.install(self.base_routes())
        r = SE.check("XYZIND", "BUY", NOW)
        self.assertFalse(r["block"], r["reasons"])
        self.assertEqual(r["support"], 1)
        self.assertTrue(any("institution net BUY" in x for x in r["reasons"]))

    def test_deals_fetched_once_per_day(self):
        net = self.install(self.base_routes())
        for s in ("ABCLTD", "XYZIND", "ORDCO", "RESCO"):
            SE.check(s, "BUY", NOW)
        n = sum(1 for u in net.calls if "bulk-deals" in u)
        self.assertEqual(n, 1)

    # 5. sab source fail -> unknown, crash nahi, block nahi (STRICT off)
    def test_unknown_fail_soft(self):
        self.install({"nseindia.com": None, "bseindia.com": None})
        r = SE.check("ABCLTD", "BUY", NOW)
        self.assertFalse(r["block"])
        self.assertEqual(r["support"], 0)
        self.assertEqual(r["status"], {"deals": "unknown", "announcements": "unknown", "events": "unknown"})

    def test_unknown_events_strict_blocks(self):
        self.install({"nseindia.com": None, "bseindia.com": None})
        SE.STRICT = True
        r = SE.check("ABCLTD", "BUY", NOW)
        self.assertTrue(r["block"])

    def test_crash_inside_is_soft(self):
        def boom(*a, **k):
            raise RuntimeError("x")
        SE._http = boom
        SE._http_plain = boom
        r = SE.check("ABCLTD", "BUY", NOW)
        self.assertFalse(r["block"])
        self.assertEqual(r["status"]["events"], "unknown")

    # 6. BSE fallback: NSE blocked, BSE ann + results calendar
    def test_bse_fallback(self):
        self.install({"nseindia.com": None, "ListofScripData": BSE_SCRIPS,
                      "AnnSubCategoryGetData": BSE_ANN, "Corpforthresults": BSE_RESULTS})
        r = SE.check("ORDCO", "BUY", NOW)
        self.assertEqual(r["status"]["announcements"], "ok")
        self.assertEqual(r["support"], 1, r["reasons"])
        r2 = SE.check("RESCO", "BUY", NOW)
        self.assertTrue(r2["block"], r2["reasons"])
        self.assertEqual(r2["status"]["events"], "ok")


class Keywords(unittest.TestCase):
    def lab(self, t):
        return SE.classify_announcement(t)[0]

    def test_table(self):
        cases = [
            ("Resignation of Chief Financial Officer (CFO)", "neg"),
            ("Statutory Auditor has resigned with immediate effect", "neg"),
            ("Search operation conducted by the Income Tax Department", "neg"),
            ("USFDA issues Warning Letter to Unit II", "neg"),
            ("Import Alert on Halol facility", "neg"),
            ("CRISIL downgrades long term rating", "neg"),
            ("Creation of pledge by promoter group", "neg"),
            ("Promoter sells 2% stake via Offer for Sale (OFS)", "neg"),
            ("Admission of application under Section 7 of IBC by NCLT", "neg"),
            ("Fire at the Company's plant at Dahej", "neg"),
            ("Disclosure of defaults on payment of interest - Nil", "neutral"),
            ("NCLT approves Scheme of Amalgamation", "neutral"),
            ("Receipt of Letter of Intent from Indian Railways", "pos"),
            ("Board approves Buyback of equity shares", "pos"),
            ("Recommendation of bonus issue 1:1", "pos"),
            ("USFDA approval for generic Tablets (ANDA approval)", "pos"),
            ("EIR received with zero 483 observations", "pos"),
            ("ICRA upgrades rating to AA+", "pos"),
            ("Board Meeting Intimation for Financial Results", "event"),
            ("Record date for interim dividend", "pos"),
            ("Notice of AGM", "event"),
            ("Analyst / Investor Meet - Intimation", "neutral"),
        ]
        bad = [(t, want, self.lab(t)) for t, want in cases if self.lab(t) != want]
        self.assertEqual(bad, [])

    def test_institution(self):
        self.assertTrue(SE.classify_client("SBI MUTUAL FUND")[0])
        self.assertTrue(SE.classify_client("LIFE INSURANCE CORPORATION OF INDIA")[0])
        self.assertTrue(SE.classify_client("GOLDMAN SACHS FUNDS - GOLDMAN SACHS INDIA EQUITY PORTFOLIO")[0])
        self.assertTrue(SE.classify_client("QUANT MUTUAL FUND - QUANT SMALL CAP FUND")[0])
        self.assertFalse(SE.classify_client("GRAVITON RESEARCH CAPITAL LLP")[0])
        self.assertFalse(SE.classify_client("QE SECURITIES LLP")[0])
        self.assertFalse(SE.classify_client("XYZ CAPITAL PRIVATE LIMITED")[0])
        self.assertFalse(SE.classify_client("ABC SECURITIES LIMITED")[0])
        self.assertFalse(SE.classify_client("RAJESH KUMAR")[0])

    def test_dates(self):
        self.assertEqual(SE._parse_dt("05-Dec-2026 18:30:12").date(), dt.date(2026, 12, 5))
        self.assertEqual(SE._parse_dt("2026-12-06T09:15:03.4733").date(), dt.date(2026, 12, 6))
        self.assertEqual(SE._parse_dt("07 Dec 2026").date(), dt.date(2026, 12, 7))
        self.assertEqual(SE._parse_dt("08-Dec-2026").date(), dt.date(2026, 12, 8))
        self.assertEqual(SE.next_trading_day(dt.date(2026, 12, 24)), dt.date(2026, 12, 28))
        self.assertEqual(SE.last_sessions(dt.date(2026, 12, 7), 5)[0], dt.date(2026, 12, 1))


if __name__ == "__main__":
    unittest.main()
