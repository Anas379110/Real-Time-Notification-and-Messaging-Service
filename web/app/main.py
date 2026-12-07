import asyncio
import hashlib
import hmac
import os
import secrets
from fastapi import FastAPI, Header, HTTPException, WebSocket, WebSocketDisconnect, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy import select
from .db import engine, Session, Base
from .models import User, Channel, Subscription, Item
from . import realtime

Base.metadata.create_all(engine)
app = FastAPI(title="Notification & Messaging Service", description="Channels, notifications, direct messages, inbox with read state, live delivery over WebSocket.")
STATIC = os.path.join(os.path.dirname(__file__), "static")
ADMIN_TOKEN = os.environ.get("ADMIN_TOKEN", "")
# live connections of THIS process: user_id -> set of websockets (single instance, no broker)
live = {}


def th(t):
    return hashlib.sha256(t.encode()).hexdigest()


def admin(tok):
    if not ADMIN_TOKEN or not tok or not hmac.compare_digest(tok, ADMIN_TOKEN):
        raise HTTPException(401, "staff token required")


def user_from(s, tok):
    u = s.scalar(select(User).where(User.token_hash == th(tok or "")))
    if not u:
        raise HTTPException(401, "user token required")
    return u


def item_json(i):
    return {"id": i.id, "kind": i.kind, "channel": i.channel, "from": i.sender, "title": i.title, "body": i.body, "read": i.read, "created": i.created.isoformat()}


async def push(user_id, payload):
    if realtime.enabled():
        return await realtime.publish_many([(user_id, payload)])
    n = 0
    for ws in list(live.get(user_id, ())):
        try:
            await ws.send_json(payload)
            n += 1
        except Exception:
            live.get(user_id, set()).discard(ws)
    return n


class NameIn(BaseModel):
    name: str = Field(min_length=2, max_length=60, pattern=r"^[A-Za-z0-9_.-]+$")


class SubIn(BaseModel):
    channel: str


class NotifyIn(BaseModel):
    channel: str
    title: str = Field(default="", max_length=120)
    body: str = Field(min_length=1, max_length=2000)


class MsgIn(BaseModel):
    to: str
    body: str = Field(min_length=1, max_length=2000)


@app.get("/health")
def health():
    return {"status": "ok", "admin_configured": bool(ADMIN_TOKEN), "live_transport": "ably" if realtime.enabled() else "in-process-websocket", "live_connections": sum(len(v) for v in live.values())}


@app.post("/api/users", status_code=201)
def new_user(b: NameIn):
    tok = secrets.token_urlsafe(24)
    with Session() as s:
        if s.scalar(select(User).where(User.name == b.name)):
            raise HTTPException(409, "name taken")
        u = User(name=b.name, token_hash=th(tok))
        s.add(u); s.commit()
        return {"id": u.id, "name": u.name, "token": tok, "note": "shown once; send as X-User-Token"}


@app.post("/api/channels", status_code=201)
def new_channel(b: NameIn, x_admin_token: str = Header(None)):
    admin(x_admin_token)
    with Session() as s:
        if s.scalar(select(Channel).where(Channel.name == b.name)):
            raise HTTPException(409, "channel exists")
        c = Channel(name=b.name); s.add(c); s.commit()
        return {"id": c.id, "name": c.name}


@app.get("/api/channels")
def channels():
    with Session() as s:
        return [{"id": c.id, "name": c.name} for c in s.scalars(select(Channel).order_by(Channel.name))]


@app.post("/api/subscriptions", status_code=201)
def subscribe(b: SubIn, x_user_token: str = Header(None)):
    with Session() as s:
        u = user_from(s, x_user_token)
        c = s.scalar(select(Channel).where(Channel.name == b.channel))
        if not c:
            raise HTTPException(404, "no such channel")
        if not s.scalar(select(Subscription).where(Subscription.user_id == u.id, Subscription.channel_id == c.id)):
            s.add(Subscription(user_id=u.id, channel_id=c.id)); s.commit()
        return {"user": u.name, "channel": c.name}


@app.post("/api/notify", status_code=201)
async def notify(b: NotifyIn, x_admin_token: str = Header(None)):
    admin(x_admin_token)
    out = []
    with Session() as s:
        c = s.scalar(select(Channel).where(Channel.name == b.channel))
        if not c:
            raise HTTPException(404, "no such channel")
        uids = [r for r in s.scalars(select(Subscription.user_id).where(Subscription.channel_id == c.id))]
        for uid in uids:
            it = Item(user_id=uid, kind="notification", channel=c.name, title=b.title, body=b.body)
            s.add(it); out.append((uid, it))
        s.commit()
        payloads = [(uid, item_json(it)) for uid, it in out]
    delivered = 0
    if realtime.enabled():
        delivered = await realtime.publish_many(payloads)
    else:
        for uid, p in payloads:
            delivered += 1 if await push(uid, p) else 0
    return {"recipients": len(payloads), "delivered_live": delivered, "stored_for_offline": len(payloads) - delivered}


@app.post("/api/messages", status_code=201)
async def send_message(b: MsgIn, x_user_token: str = Header(None)):
    with Session() as s:
        me = user_from(s, x_user_token)
        to = s.scalar(select(User).where(User.name == b.to))
        if not to:
            raise HTTPException(404, "no such user")
        it = Item(user_id=to.id, kind="message", sender=me.name, title="", body=b.body)
        s.add(it); s.commit()
        p = item_json(it); uid = to.id
    n = await push(uid, p)
    return {"id": p["id"], "delivered_live": bool(n)}


@app.get("/api/realtime/token")
def realtime_token(x_user_token: str = Header(None)):
    if not realtime.enabled():
        raise HTTPException(404, "hosted realtime is not configured; use /ws")
    with Session() as s:
        u = user_from(s, x_user_token)
        return {"token": realtime.make_token(u.id), "channel": realtime.channel_for(u.id), "ttl": 3600}


@app.get("/api/inbox")
def inbox(unread: bool = False, limit: int = Query(50, le=200), x_user_token: str = Header(None)):
    with Session() as s:
        u = user_from(s, x_user_token)
        q = select(Item).where(Item.user_id == u.id)
        if unread:
            q = q.where(Item.read == False)  # noqa: E712
        return [item_json(i) for i in s.scalars(q.order_by(Item.id.desc()).limit(limit))]


@app.post("/api/inbox/{item_id}/read")
def mark_read(item_id: int, x_user_token: str = Header(None)):
    with Session() as s:
        u = user_from(s, x_user_token)
        it = s.get(Item, item_id)
        if not it or it.user_id != u.id:
            raise HTTPException(404, "not found")
        it.read = True; s.commit()
        return item_json(it)


@app.websocket("/ws")
async def ws_endpoint(ws: WebSocket, token: str = ""):
    with Session() as s:
        u = s.scalar(select(User).where(User.token_hash == th(token)))
        uid = u.id if u else None
    if uid is None:
        await ws.close(code=4401)
        return
    await ws.accept()
    live.setdefault(uid, set()).add(ws)
    try:
        while True:
            await ws.receive_text()  # keep-alive; clients may send "ping"
            await ws.send_json({"pong": True})
    except WebSocketDisconnect:
        pass
    finally:
        live.get(uid, set()).discard(ws)


@app.get("/")
def index():
    return FileResponse(os.path.join(STATIC, "index.html"))


app.mount("/static", StaticFiles(directory=STATIC), name="static")
