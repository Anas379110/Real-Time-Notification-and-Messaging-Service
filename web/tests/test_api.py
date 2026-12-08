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


def test_ably_jwt_and_publish(monkeypatch):
    import base64, hashlib, hmac, json, asyncio, httpx
    from app import realtime
    key = "appid.keyid:topsecretvalue"
    tok = realtime.make_token(7, key=key, now=1000)
    h, c, sg = tok.split(".")
    pad = lambda x: x + "=" * (-len(x) % 4)
    assert json.loads(base64.urlsafe_b64decode(pad(h)))["kid"] == "appid.keyid"
    claims = json.loads(base64.urlsafe_b64decode(pad(c)))
    assert json.loads(claims["x-ably-capability"]) == {"inbox:7": ["subscribe"]}
    assert claims["exp"] - claims["iat"] == 3600
    good = base64.urlsafe_b64encode(hmac.new(b"topsecretvalue", (h + "." + c).encode(), hashlib.sha256).digest()).rstrip(b"=").decode()
    assert sg == good
    calls = []
    def handler(req):
        if str(req.url).endswith("/requestToken"):
            calls.append((str(req.url), json.loads(req.content), req.headers["authorization"].startswith("Basic ")))
            return httpx.Response(200, json={"token": "faketoken", "expires": 99999999999999})
        calls.append((str(req.url), json.loads(req.content), req.headers["authorization"].startswith("Bearer ")))
        return httpx.Response(201, json={})
    monkeypatch.setattr(realtime, "ABLY_KEY", key)
    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as cl:
            return await realtime.publish_many([(1, {"id": 5}), (2, {"id": 6})], client=cl)
    assert asyncio.run(go()) == 2
    assert [u for u, _, _ in calls if "/channels/" in u] == ["https://rest.ably.io/channels/inbox:1/messages",
                                                              "https://rest.ably.io/channels/inbox:2/messages"]
    assert all(auth for _, _, auth in calls)
    pubs = [c for c in calls if "/channels/" in c[0]]
    assert all(c[1]["name"] == "item" and c[1]["clientId"] == "notify-server" for c in pubs)


def test_token_endpoint_off_without_key():
    r = c.get("/api/realtime/token", headers={"x-user-token": "x"})
    assert r.status_code == 404


def test_notify_publishes_via_ably_when_configured(monkeypatch):
    from app import realtime
    got = []
    async def fake(pairs, client=None):
        got.extend(pairs); return len(pairs)
    monkeypatch.setattr(realtime, "ABLY_KEY", "a.b:c")
    monkeypatch.setattr(realtime, "publish_many", fake)
    h, t = user("ablyuser")
    c.post("/api/channels", json={"name": "ablych"}, headers=A)
    c.post("/api/subscriptions", json={"channel": "ablych"}, headers=h)
    r = c.post("/api/notify", json={"channel": "ablych", "body": "hello"}, headers=A)
    assert r.status_code == 201 and r.json()["delivered_live"] == 1 and got and got[0][1]["body"] == "hello"
    tk = c.get("/api/realtime/token", headers=h)
    assert tk.status_code == 200 and tk.json()["channel"].startswith("inbox:")
    assert c.get("/health").json()["live_transport"] == "ably"
