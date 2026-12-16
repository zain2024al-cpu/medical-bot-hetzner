"""زر «إيقاف إرسال التقارير» أُزيل: لا يظهر، والضغط على الزر القديم يعيد التفعيل."""
import asyncio
from types import SimpleNamespace

from bot import broadcast_control as bc
from bot.keyboards import admin_main_kb, reports_group_management_kb


def _texts(kb):
    rows = getattr(kb, "keyboard", None) or kb.inline_keyboard
    return [getattr(b, "text", b) for r in rows for b in r]


def test_toggle_button_gone_from_admin_keyboards():
    assert not any("إرسال التقارير" in t for t in _texts(admin_main_kb()))
    assert not any("إعدادات البث" in t for t in _texts(reports_group_management_kb()))


def test_stale_stop_button_reenables(monkeypatch):
    from bot.handlers.admin import admin_start as st
    monkeypatch.setattr(st, "is_admin", lambda uid: True)
    bc.set_broadcast_enabled(False)
    replies = []

    async def reply_text(text, **k):
        replies.append(text)
    upd = SimpleNamespace(effective_user=SimpleNamespace(id=1),
                          message=SimpleNamespace(reply_text=reply_text))
    asyncio.run(st.handle_toggle_broadcast_button(upd, SimpleNamespace(user_data={})))
    assert bc.is_broadcast_enabled() is True
    assert replies and "مفعّل دائماً" in replies[0]
