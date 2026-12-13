"""📊 تحليل البيانات: زر قديم بعد ضياع الجلسة لا يُسقط البوت (KeyError: None)."""
import asyncio
from types import SimpleNamespace

import bot.handlers.admin.admin_data_analysis as da


class _Q:
    def __init__(self, data):
        self.data = data
        self.edits = []

    async def answer(self, *a, **k):
        pass

    async def edit_message_text(self, text, reply_markup=None, **k):
        self.edits.append((text, reply_markup))


def _press(data, user_data):
    q = _Q(data)
    upd = SimpleNamespace(callback_query=q, effective_user=SimpleNamespace(id=1))
    asyncio.run(da.handle_data_analysis_callback.__wrapped__(upd, SimpleNamespace(user_data=user_data)))
    return q


def test_old_tier_button_after_lost_session_shows_menu():
    cb = da._TIER_META[da._TIERS[-1]]["cb"]          # آخر طبقة ⇒ «الكل» يشغّل التحليل مباشرة
    q = _press(f"{da._PFX}:{cb}:all", {})             # جلسة فارغة (بعد إعادة التشغيل)
    text, kb = q.edits[-1]
    assert "انتهت جلسة التحليل" in text
    assert any(b.callback_data == f"{da._PFX}:type:dashboard" for r in kb.inline_keyboard for b in r)


def test_old_period_button_after_lost_session_shows_menu():
    q = _press(f"{da._PFX}:mo:pick:2026:11", {})
    assert "انتهت جلسة التحليل" in q.edits[-1][0]


def test_unknown_type_is_rejected():
    q = _press(f"{da._PFX}:type:bogus", {})
    assert "انتهت جلسة التحليل" in q.edits[-1][0]
