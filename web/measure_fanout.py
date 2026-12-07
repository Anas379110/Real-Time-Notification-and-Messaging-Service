"""Local measurement used in the README: publish to 100 live WebSocket connections. Run from web/: python measure_fanout.py"""
import os, statistics, time, contextlib
os.environ["DATABASE_URL"] = "sqlite:///./m.db"; os.environ["ADMIN_TOKEN"] = "adm"
if os.path.exists("m.db"): os.remove("m.db")
from fastapi.testclient import TestClient
from app.main import app
c = TestClient(app); A = {"X-Admin-Token": "adm"}
c.post("/api/channels", json={"name": "all"}, headers=A)
toks = []
for i in range(100):
    r = c.post("/api/users", json={"name": f"u{i}"}).json(); toks.append(r["token"])
    c.post("/api/subscriptions", json={"channel": "all"}, headers={"X-User-Token": r["token"]})
with contextlib.ExitStack() as st:
    wss = [st.enter_context(c.websocket_connect(f"/ws?token={t}")) for t in toks]
    ts = []
    for k in range(15):
        t0 = time.perf_counter(); c.post("/api/notify", json={"channel": "all", "body": f"m{k}"}, headers=A)
        for w in wss: w.receive_json()
        ts.append((time.perf_counter() - t0) * 1000)
print("median ms:", round(statistics.median(ts), 1), "max:", round(max(ts), 1))
os.remove("m.db")
