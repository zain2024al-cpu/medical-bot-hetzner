"""شاشات دمج الهويّة/الاعتماد: نصوص متغيّرة فيها `_` يجب ألّا تكسر Markdown.

قبل الإصلاح: أسماء الجداول (daily_patients) ومفاتيح الصلاحيات
(general_services) دخلت رسالة parse_mode="Markdown" خاماً ⇒ تيليجرام رفضها
(Can't parse entities) فبقيت شاشة دمج «هاشم» معلّقة بلا أي رسالة.
"""

import asyncio
import re
from types import SimpleNamespace

import pytest


def _legacy_md_ok(text: str) -> bool:
    """تقريب لمحلّل Markdown القديم في تيليجرام: بعد إزالة المهرَّب وما داخل
    `...`، يجب أن يكون عدد `_` و`*` زوجياً (كل كيان مُغلَق)."""
    t = re.sub(r"\\[_*`\[]", "", text)
    t = re.sub(r"`[^`]*`", "", t)
    return t.count("`") == 0 and t.count("_") % 2 == 0 and t.count("*") % 2 == 0 \
        and "_" not in t


class _Q:
    def __init__(self, data):
        self.data = data
        self.from_user = SimpleNamespace(id=1)
        self.sent = []

    async def answer(self, *a, **k):
        pass

    async def edit_message_text(self, text, reply_markup=None, parse_mode=None):
        self.sent.append((text, parse_mode))


def _update(q):
    return SimpleNamespace(callback_query=q, effective_user=SimpleNamespace(id=1),
                           effective_chat=SimpleNamespace(id=1), message=None)


_P = {
    "old": 111, "new": 222,
    "tables": {"daily_patients": (3, 0), "reports": (5, 0), "translator_evaluations": (2, 0)},
    "has_submitted": True, "submitted_old": 4,
    "mod_old": ["general_services", "healthcare"], "mod_new": [],
    "skipped": [("followup_tracking", "x")],
    "dir_old": {"name": "هاشم_الأول"}, "dir_new": None, "total": 14,
}


@pytest.fixture
def admin(monkeypatch):
    import bot.shared_auth as auth
    import bot.handlers.admin.decorators as deco
    monkeypatch.setattr(auth, "is_admin", lambda uid: True)
    if hasattr(deco, "is_admin"):
        monkeypatch.setattr(deco, "is_admin", lambda uid: True)
    import services.translator_merge_service as svc
    monkeypatch.setattr(svc, "preview", lambda o, n: _P)
    monkeypatch.setattr(svc, "merge", lambda o, n, name: {
        "total": 14, "granted": ["general_services"], "user_disabled": True})


def test_merge_preview_markdown_is_valid(admin):
    from bot.handlers.admin import admin_users_management as m
    q = _Q("aum:mrg:111:222")
    asyncio.run(m.handle_merge_preview(_update(q), SimpleNamespace(user_data={})))
    text, mode = q.sent[-1]
    assert mode == "Markdown"
    assert "daily\\_patients" in text and "general\\_services" in text
    assert _legacy_md_ok(text), text


def test_merge_apply_success_markdown_is_valid(admin):
    from bot.handlers.admin import admin_users_management as m
    q = _Q("aum:mrgok:111:222")
    asyncio.run(m.handle_merge_apply(_update(q), SimpleNamespace(user_data={})))
    text, _ = q.sent[-1]
    assert "تمّ دمج" in text and _legacy_md_ok(text), text


def test_checker_catches_the_old_bug():
    assert not _legacy_md_ok("• daily_patients: 3\n• reports: 5")


def test_patient_report_cancel_button_has_handler():
    """زر «❌ إلغاء» في تقرير المريض (pr2:cancel) كان بلا معالِج مسجَّل."""
    from telegram.ext import Application, CallbackQueryHandler
    from bot.handlers.admin import admin_patient_report_v2 as pr2
    app = Application.builder().token("123:TEST").build()
    pr2.register(app)
    hits = [h.callback for hs in app.handlers.values() for h in hs
            if isinstance(h, CallbackQueryHandler) and h.pattern and h.pattern.match("pr2:cancel")]
    assert hits == [pr2.handle_departments]
