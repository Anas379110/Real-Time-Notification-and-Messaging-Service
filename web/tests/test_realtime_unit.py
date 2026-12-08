import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import realtime  # noqa: E402


class FakeResp:
    def __init__(self, code, text=""):
        self.status_code = code
        self.text = text


class FakeClient:
    def __init__(self, codes):
        self.codes = list(codes)
        self.calls = []
        self.closed = False

    async def post(self, url, json=None, auth=None):
        self.calls.append((url, json, auth))
        return FakeResp(self.codes.pop(0))

    async def aclose(self):
        self.closed = True


def run(coro):
    return asyncio.run(coro)


def test_publish_many_uses_per_channel_rest_endpoint(monkeypatch):
    monkeypatch.setattr(realtime, "ABLY_KEY", "app.keyid:secret")
    monkeypatch.setattr(realtime, "ABLY_REST", "https://rest.ably.io")
    fc = FakeClient([201, 201])
    n = run(realtime.publish_many([(7, {"id": 1}), (8, {"id": 2})], client=fc))
    assert n == 2
    assert [c[0] for c in fc.calls] == ["https://rest.ably.io/channels/inbox:7/messages",
                                        "https://rest.ably.io/channels/inbox:8/messages"]
    assert all(c[2] == ("app.keyid", "secret") for c in fc.calls)


def test_publish_many_counts_only_accepted(monkeypatch):
    monkeypatch.setattr(realtime, "ABLY_KEY", "app.keyid:secret")
    fc = FakeClient([201, 400])
    n = run(realtime.publish_many([(7, {}), (8, {})], client=fc))
    assert n == 1
