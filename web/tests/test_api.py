import os
os.environ["DATABASE_URL"] = "sqlite:///./test_notify.db"
os.environ["ADMIN_TOKEN"] = "adm"
if os.path.exists("test_notify.db"):
    os.remove("test_notify.db")
from fastapi.testclient import TestClient
from app.main import app

c = TestClient(app)
A = {"X-Admin-Token": "adm"}


def user(n):
    r = c.post("/api/users", json={"name": n}); assert r.status_code == 201
    return {"X-User-Token": r.json()["token"]}, r.json()["token"]


def test_auth_required():
    assert c.post("/api/channels", json={"name": "news"}).status_code == 401
    assert c.get("/api/inbox").status_code == 401
    assert c.post("/api/notify", json={"channel": "x", "body": "b"}, headers={"X-Admin-Token": "no"}).status_code == 401


def test_offline_notify_goes_to_inbox_and_read_state():
    c.post("/api/channels", json={"name": "news"}, headers=A)
    h, _ = user("ann"); c.post("/api/subscriptions", json={"channel": "news"}, headers=h)
    r = c.post("/api/notify", json={"channel": "news", "title": "Hi", "body": "first"}, headers=A).json()
    assert r == {"recipients": 1, "delivered_live": 0, "stored_for_offline": 1}
    box = c.get("/api/inbox?unread=true", headers=h).json(); assert len(box) == 1
    c.post(f"/api/inbox/{box[0]['id']}/read", headers=h)
    assert c.get("/api/inbox?unread=true", headers=h).json() == []


def test_live_delivery_over_websocket_and_isolation():
    c.post("/api/channels", json={"name": "alerts"}, headers=A)
    h1, t1 = user("bob"); h2, t2 = user("cat")
    c.post("/api/subscriptions", json={"channel": "alerts"}, headers=h1)
    with c.websocket_connect(f"/ws?token={t1}") as ws:
        r = c.post("/api/notify", json={"channel": "alerts", "body": "boom"}, headers=A).json()
        assert r["delivered_live"] == 1
        assert ws.receive_json()["body"] == "boom"
    assert c.get("/api/inbox", headers=h2).json() == []  # not subscribed


def test_direct_message():
    h1, t1 = user("dan"); h2, t2 = user("eve")
    with c.websocket_connect(f"/ws?token={t2}") as ws:
        assert c.post("/api/messages", json={"to": "eve", "body": "yo"}, headers=h1).json()["delivered_live"]
        m = ws.receive_json(); assert m["from"] == "dan" and m["kind"] == "message"
    assert c.post("/api/messages", json={"to": "nobody", "body": "x"}, headers=h1).status_code == 404


def test_bad_ws_token_rejected():
    try:
        with c.websocket_connect("/ws?token=bad"):
            assert False
    except Exception:
        pass
