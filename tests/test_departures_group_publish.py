"""📢 نشر المغادرين في القروب: لا «تم النشر» إلا إذا وصل فعلاً، والسبب وإعادة النشر عند الفشل."""
import asyncio
from types import SimpleNamespace

import pytest
from telegram.error import BadRequest, ChatMigrated, Forbidden

import modules.general_services.report_publisher as rp
from test_patient_exit import SL, _cbs, _press_factory, _seed, _type  # noqa: F401

GROUP = -100111


class Bot:
    def __init__(self, fail=None):
        self.fail, self.sent = fail or {}, []

    async def send_message(self, chat_id, text, parse_mode=None, **k):
        if chat_id in self.fail:
            raise self.fail[chat_id]
        self.sent.append(chat_id)


@pytest.fixture(autouse=True)
def group(monkeypatch):
    monkeypatch.setattr(rp, "GENERAL_SERVICES_GROUP_ID", str(GROUP))
    monkeypatch.setattr(rp, "ADMIN_IDS", [])


def _pub(bot):
    return asyncio.run(rp.publish(bot, rp.GSPublishData("departures", "خطة", "✈️", ["س"], private_copies=False,
                                                       created_by_id=7)))


def test_reason_returned_when_group_did_not_receive(monkeypatch):
    ok = Bot()
    assert _pub(ok) is None and ok.sent == [GROUP]
    for exc, word in ((Forbidden("Forbidden: bot was kicked from the supergroup chat"), "ليس عضواً"),
                      (BadRequest("Chat not found"), "غير موجود"),
                      (BadRequest("Not enough rights to send text messages to the chat"), "صلاحية")):
        bot = Bot({GROUP: exc})
        assert word in _pub(bot)
        assert bot.sent == [7]                      # نسخة احتياطية خاصة للمُدخِل
    monkeypatch.setattr(rp, "GENERAL_SERVICES_GROUP_ID", "")
    assert "لم يُضبط" in _pub(Bot())


def test_follows_group_upgraded_to_supergroup():
    bot = Bot({GROUP: ChatMigrated(-100222)})
    assert _pub(bot) is None and bot.sent == [-100222]


def test_admin_sees_failure_then_republishes(SL, monkeypatch):
    pid, _ = _seed(SL)
    import bot.handlers.admin.admin_patient_exit as w
    monkeypatch.setattr(w, "is_admin", lambda uid: True)
    bot = Bot({GROUP: Forbidden("bot was kicked")})
    ctx, user = SimpleNamespace(user_data={}, bot=bot), SimpleNamespace(id=1, full_name="أ")
    press = _press_factory(w, ctx, user)
    for d in (f"pex:start:{pid}:0", "pex:type:traveled", "pex:next", "pex:date:0"):
        asyncio.run(press(d))
    _type(w, ctx, user, "دلهي"); _type(w, ctx, user, "عدن")
    while ctx.user_data["_pex"]["step"] != "confirm":
        step = ctx.user_data["_pex"]["step"]
        asyncio.run(press({"transit": "pex:fset", "comps": "pex:next", "note": "pex:skipnote"}.get(step, "pex:fskip")))
    t, kb = asyncio.run(press("pex:go"))
    assert "تم التسجيل" in t and "لم تصل" in t and "ليس عضواً" in t and "نُشرت" not in t
    assert "pex:repub" in _cbs(kb)
    t, kb = asyncio.run(press("pex:repub"))
    assert "لم تصل" in t and "pex:repub" in _cbs(kb)
    bot.fail.clear()                                 # أُصلح القروب
    t, kb = asyncio.run(press("pex:repub"))
    assert "نُشرت" in t and bot.sent[-1] == GROUP and "_pex_unpublished" not in ctx.user_data


def test_services_form_does_not_claim_success():
    from modules.general_services.departures.views import build_success
    assert "ونشر" in build_success(5, "أ")[0]
    t = build_success(5, "أ", "البوت ليس عضواً")[0]
    assert "لم يكتمل" in t and "ونشر" not in t


def test_files_are_not_posted_as_photos_and_none_dropped():
    from telegram import InputMediaPhoto

    class FileBot(Bot):
        def __init__(self, reject=False):
            super().__init__(); self.posts, self.reject = [], reject

        async def send_photo(self, chat_id, photo, caption=None):
            self.posts.append(("photo", [photo]))

        async def send_document(self, chat_id, document, caption=None):
            if self.reject:
                raise BadRequest("wrong file")
            self.posts.append(("doc", [document]))

        async def send_media_group(self, chat_id, media):
            kind = "photo" if isinstance(media[0], InputMediaPhoto) else "doc"
            self.posts.append((kind, [m.media for m in media]))

    def go(bot, images):
        return asyncio.run(rp.publish(bot, rp.GSPublishData("departures", "خ", "🛫", ["س"], images=images)))

    pdf = {"file_id": "PDF", "mime_type": "application/pdf", "width": 0}
    img_file = {"file_id": "IMG", "mime_type": "image/jpeg", "width": 0}      # صورة أُرسلت كملف
    b = FileBot()
    assert go(b, [{"file_id": f"P{i}", "mime_type": "image/jpeg", "width": 90} for i in range(11)] + [pdf, img_file]) is None
    assert [(k, len(v)) for k, v in b.posts] == [("photo", 10), ("photo", 1), ("doc", 2)]
    assert "تعذّر نشر 1" in go(FileBot(reject=True), [pdf])
