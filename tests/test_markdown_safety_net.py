"""🛟 شبكة أمان Markdown: رسالة برمز غير مُغلق تُعاد بلا تنسيق، وما عداها يمرّ كما هو."""

import asyncio

import pytest
from telegram.error import BadRequest
from telegram.ext import ExtBot

from core import markdown_safety_net as net


def test_plain_retry_payload():
    d = {"chat_id": 1, "text": "**دمج:** daily_patients `x` *y*", "parse_mode": "Markdown"}
    r = net.plain_retry_payload(d)
    assert r == {"chat_id": 1, "text": "دمج: daily_patients x y"}       # الـ_ تبقى
    assert net.plain_retry_payload({"text": "x"}) is None                  # بلا تنسيق ⇒ لا إعادة
    r = net.plain_retry_payload({"caption": "*a*", "parse_mode": "Markdown", "caption_entities": []})
    assert r == {"caption": "a"}


@pytest.fixture
def fake_post(monkeypatch):
    """يستبدل _do_post الأصلي بمزيّف **قبل** التركيب، ثم يُرجَع كما كان."""
    calls = []
    behaviour = {}

    async def original(self, endpoint, data, *a, **k):
        calls.append(dict(data))
        exc = behaviour.get(len(calls))
        if exc:
            raise exc
        return {"ok": True}

    monkeypatch.setattr(ExtBot, "_do_post", original)
    monkeypatch.delattr(ExtBot, net._INSTALLED_ATTR, raising=False)
    assert net.install() is True
    assert net.install() is False                                         # مرة واحدة فقط
    yield calls, behaviour
    monkeypatch.delattr(ExtBot, net._INSTALLED_ATTR, raising=False)


def _post(data):
    bot = ExtBot.__new__(ExtBot)
    return asyncio.run(ExtBot._do_post(bot, "editMessageText", data))


def test_parse_error_retried_without_markdown(fake_post):
    calls, behaviour = fake_post
    behaviour[1] = BadRequest("Can't parse entities: can't find end of the entity starting at byte offset 311")
    assert _post({"text": "• daily_patients: 3", "parse_mode": "Markdown"}) == {"ok": True}
    assert len(calls) == 2 and "parse_mode" not in calls[1]
    assert calls[1]["text"] == "• daily_patients: 3"


def test_other_errors_untouched(fake_post):
    calls, behaviour = fake_post
    behaviour[1] = BadRequest("Message is not modified")
    with pytest.raises(BadRequest):
        _post({"text": "x", "parse_mode": "Markdown"})
    assert len(calls) == 1


def test_parse_error_without_parse_mode_reraised(fake_post):
    calls, behaviour = fake_post
    behaviour[1] = BadRequest("Can't parse entities")
    with pytest.raises(BadRequest):
        _post({"text": "x"})
    assert len(calls) == 1
