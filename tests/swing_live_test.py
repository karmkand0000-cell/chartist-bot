import os, sys; sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ["DRY_RUN"] = "1"
import datetime as dt, swing_tcm, live, calls
live.save_state = lambda *a, **k: None
found = swing_tcm.find_calls(max_calls=2)
st = {"calls": [], "meta": {}}
for c in found:
    live.post_new_call(st, c, "swing", dt.datetime.now(calls.IST))
print(f"\nAaj ki swing calls: {len(found)}")
# rerun 1796233389
