"""👥 تعديل مترجم التقرير لا يُنشئ حساباً وهمياً، والقوائم لا تعرض الوهمي القديم."""
import asyncio
from types import SimpleNamespace

from db.models import Report, TranslatorDirectory, User
from test_patient_exit import SL, _Q  # noqa: F401


def test_editing_report_translator_creates_no_user(SL, monkeypatch):
    import bot.handlers.user.user_reports_edit as e
    monkeypatch.setattr(e, "SessionLocal", SL)

    async def shown(q, c):
        return "fields"
    monkeypatch.setattr(e, "show_field_selection", shown)
    with SL() as s:
        s.add_all([TranslatorDirectory(translator_id=7345544036, name="ادريس"),
                   User(tg_user_id=7345544036, full_name="Edress")])
        r = Report(translator_name="زيد"); s.add(r); s.commit(); rid = r.id
    ctx = SimpleNamespace(user_data={"edit_report_id": rid, "current_report_data": {}})
    upd = SimpleNamespace(callback_query=_Q("edit_translator:ادريس"))
    assert asyncio.run(e.handle_translator_selection(upd, ctx)) == "fields"
    with SL() as s:
        assert s.query(User).count() == 1
        r = s.get(Report, rid)
        assert (r.translator_id, r.translator_name) == (7345544036, "ادريس")


def test_lists_and_search_skip_accounts_without_telegram_id(SL, monkeypatch):
    import bot.handlers.admin.admin_name_search as ns
    import bot.handlers.admin.admin_users_management as m
    monkeypatch.setattr(m, "SessionLocal", SL)
    with SL() as s:
        s.add_all([User(tg_user_id=5, full_name="Edress", is_approved=True),
                   User(full_name="ادريس", is_approved=True)]); s.commit()
    for render in (lambda q: m._render_list(q, "all", 0), lambda q: m._render_perm_list(q, 0)):
        q = _Q("x")
        asyncio.run(render(q))
        text, kb = q.edits[-1]
        assert "العدد: 1" in text and "ادريس" not in str(kb.to_dict())
    assert [u.full_name for u in ns._users("all")] == ["Edress"]


def test_startup_creates_no_account_for_name_without_real_id(SL, monkeypatch):
    import db.session as dbs
    with SL() as s:
        s.add(TranslatorDirectory(translator_id=7345544036, name="ادريس")); s.commit()
        s.add(TranslatorDirectory(translator_id=None, name="زين")); s.commit()      # الأدمن أضاف اسماً بلا آيدي
        s.add(User(full_name="زين")); s.commit()
        monkeypatch.setattr(dbs, "engine", s.get_bind())
    dbs._ensure_schema_compatibility()
    with SL() as s:
        assert {(u.tg_user_id, u.full_name) for u in s.query(User)} == {(7345544036, "ادريس"), (None, "زين")}
