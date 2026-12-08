import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app import realtime  # noqa: E402

import pytest


@pytest.fixture(autouse=True)
def _clear_token_cache():
    realtime._tok_cache = None
    yield
    realtime._tok_cache = None


class FakeResp:
    def __init__(self, code, text=""):
        self.status_code = code
        self.text = text


class FakeClient:
    def __init__(self, codes, token_code=200):
        self.codes = list(codes)
        self.calls = []
        self.closed = False
        self.token_code = token_code

    async def post(self, url, json=None, auth=None, headers=None):
        self.calls.append((url, json, auth, headers))
        if url.endswith("/requestToken"):
            return FakeTokenResp(self.token_code)
        return FakeResp(self.codes.pop(0))

    async def aclose(self):
        self.closed = True


class FakeTokenResp:
    def __init__(self, code):
        self.status_code = code
        self.text = ""

    def raise_for_status(self):
        if self.status_code >= 300:
            raise RuntimeError("token http " + str(self.status_code))

    def json(self):
        return {"token": "faketoken", "expires": 99999999999999}


def run(coro):
    return asyncio.run(coro)


def test_publish_many_uses_per_channel_rest_endpoint(monkeypatch):
    monkeypatch.setattr(realtime, "ABLY_KEY", "app.keyid:secret")
    monkeypatch.setattr(realtime, "ABLY_REST", "https://rest.ably.io")
    fc = FakeClient([201, 201])
    n = run(realtime.publish_many([(7, {"id": 1}), (8, {"id": 2})], client=fc))
    assert n == 2
    pubs = [c for c in fc.calls if "/channels/" in c[0]]
    assert [c[0] for c in pubs] == ["https://rest.ably.io/channels/inbox:7/messages",
                                    "https://rest.ably.io/channels/inbox:8/messages"]
    assert all(c[3]["Authorization"] == "Bearer faketoken" for c in pubs)
    assert all(c[1]["clientId"] == "notify-server" for c in pubs)
    tok = [c for c in fc.calls if c[0].endswith("/requestToken")]
    assert tok and tok[0][2] == ("app.keyid", "secret")


def test_publish_many_counts_only_accepted(monkeypatch):
    monkeypatch.setattr(realtime, "ABLY_KEY", "app.keyid:secret")
    fc = FakeClient([201, 400])
    n = run(realtime.publish_many([(7, {}), (8, {})], client=fc))
    assert n == 1
