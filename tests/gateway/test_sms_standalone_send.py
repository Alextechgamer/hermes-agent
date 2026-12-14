"""Out-of-process SMS delivery through the registered standalone sender (R146).

``_standalone_send`` stripped markdown with a helper that used ``re``
without importing it, so every standalone SMS (e.g. cron delivery with the
gateway down) failed with a NameError before any request was made. These
tests drive the sender registered by the plugin's ``register()`` against a
stub ``aiohttp`` transport — no real Twilio request is made.
"""

from __future__ import annotations

import asyncio
import sys
import types

import pytest


class _FakeResponse:
    status = 201

    async def json(self):
        return {"sid": "SMfake"}

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False


class _FakeFormData:
    def __init__(self):
        self.fields = {}

    def add_field(self, name, value):
        self.fields[name] = value


def _fake_aiohttp(requests):
    class _FakeSession:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        def post(self, url, *, data=None, headers=None, **kwargs):
            requests.append({"url": url, "fields": dict(data.fields)})
            return _FakeResponse()

    return types.SimpleNamespace(
        ClientSession=_FakeSession,
        ClientTimeout=lambda **kw: None,
        FormData=_FakeFormData,
    )


@pytest.fixture
def standalone_sender(monkeypatch):
    import gateway.platforms.base as base
    import plugins.platforms.sms.adapter as sms

    requests: list[dict] = []
    monkeypatch.setitem(sys.modules, "aiohttp", _fake_aiohttp(requests))
    monkeypatch.setattr(base, "resolve_proxy_url", lambda *a, **k: None)
    secrets = {"TWILIO_ACCOUNT_SID": "ACtest", "TWILIO_AUTH_TOKEN": "tok"}
    monkeypatch.setattr(
        sms, "_get_scoped_secret", lambda name, default=None: secrets.get(name, default)
    )
    monkeypatch.setenv("TWILIO_PHONE_NUMBER", "+15550001111")

    registered = {}

    class _Ctx:
        def register_platform(self, **kwargs):
            registered.update(kwargs)

    sms.register(_Ctx())
    return registered["standalone_sender_fn"], requests


def test_plain_message_is_sent_once(standalone_sender):
    send, requests = standalone_sender
    pconfig = types.SimpleNamespace(api_key="tok")

    result = asyncio.run(send(pconfig, "+15559876543", "hello there"))

    assert result.get("success") is True, result
    assert len(requests) == 1
    assert requests[0]["fields"]["Body"] == "hello there"
    assert requests[0]["fields"]["To"] == "+15559876543"


def test_formatted_message_is_stripped_and_sent_once(standalone_sender):
    send, requests = standalone_sender
    pconfig = types.SimpleNamespace(api_key="tok")

    result = asyncio.run(
        send(pconfig, "+15559876543", "## Report\n**Done**: see [docs](https://x.y) and `code`")
    )

    assert result.get("success") is True, result
    assert len(requests) == 1
    assert requests[0]["fields"]["Body"] == "Report\nDone: see docs and code"
