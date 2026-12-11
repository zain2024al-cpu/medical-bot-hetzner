"""🚪 خروج المريض (سفر/وفاة) — تحديث موحّد للأنظمة الثلاثة + توثيق الخدمات."""
import asyncio
import json
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import db.session as dbs
from db.models import Base, Patient, ArrivalPatient, ArrivalCompanion, ResidencyPerson
import services.patient_exit_service as ex


@pytest.fixture
def SL(monkeypatch):
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=eng)
    SL = sessionmaker(bind=eng)
    monkeypatch.setattr(dbs, "SessionLocal", SL)
    # ⚠️ test_healthcare_flows يستبدل get_db نهائياً عند استيراده — نثبّته هنا
    from contextlib import contextmanager

    @contextmanager
    def _get_db():
        s = SL()
        try:
            yield s
            s.commit()
        finally:
            s.close()
    monkeypatch.setattr(dbs, "get_db", _get_db)
    return SL


def _seed(SL):
    with SL() as s:
        root = Patient(full_name="سعيد علي", patient_type="companion_parent")
        s.add(root); s.flush()
        s.add_all([Patient(full_name="أم سعيد", patient_type="companion", companion_of_id=root.id),
                   Patient(full_name="أخو سعيد", patient_type="companion", companion_of_id=root.id),
                   Patient(full_name="مريض آخر", patient_type="general")])
        arr = ArrivalPatient(name="سعيد علي", arrival_status="active")
        s.add(arr); s.flush()
        rp = ResidencyPerson(name="سعيد علي")
        s.add(rp); s.flush()
        s.add_all([ResidencyPerson(name="أم سعيد", parent_id=rp.id),
                   ResidencyPerson(name="أخو سعيد", parent_id=rp.id)])
        s.commit()
        return root.id, arr.id


def test_companions_listed(SL):
    pid, _ = _seed(SL)
    assert ex.get_patient_companions(pid) == ["أم سعيد", "أخو سعيد"]


def test_apply_exit_updates_all_systems(SL):
    pid, arr_id = _seed(SL)
    r = ex.apply_exit(pid, "traveled", "2026-12-10", ["أم سعيد"], "رحلة 123", 7, "أدمن")
    assert r["residency_frozen"] == 2          # المريض + المرافقة المغادرة فقط
    with SL() as s:
        p = s.get(Patient, pid)
        assert p.archived_at and p.exit_type == "traveled" and p.exit_date == "2026-12-10"
        assert json.loads(p.exit_companions) == ["أم سعيد"]
        comps = {c.full_name: c.archived_at for c in s.query(Patient).filter_by(companion_of_id=pid)}
        assert comps["أم سعيد"] is not None and comps["أخو سعيد"] is None
        frozen = {r.name: r.frozen_at for r in s.query(ResidencyPerson)}
        assert frozen["سعيد علي"] and frozen["أم سعيد"] and frozen["أخو سعيد"] is None
        assert s.query(Patient).filter_by(full_name="مريض آخر").one().archived_at is None

    pend = ex.pending_documentation()
    assert [(i["id"], i["arrival_id"]) for i in pend] == [(pid, arr_id)]

    # توثيق الخدمات ⇒ يخرج من قائمة الانتظار
    assert ex.mark_documented_by_arrival_ids([arr_id]) == 1
    assert ex.pending_documentation() == []


def test_revert_restores_everything(SL):
    pid, arr_id = _seed(SL)
    ex.apply_exit(pid, "deceased", "2026-12-11", ["أم سعيد", "أخو سعيد"])
    ex.mark_documented(pid)
    with SL() as s:
        s.get(ArrivalPatient, arr_id).arrival_status = "departed"; s.commit()

    assert ex.revert_exit(pid) == "سعيد علي"
    with SL() as s:
        p = s.get(Patient, pid)
        assert p.archived_at is None and p.exit_type is None and p.exit_documented_at is None
        assert all(c.archived_at is None for c in s.query(Patient).filter_by(companion_of_id=pid))
        assert all(r.frozen_at is None for r in s.query(ResidencyPerson))
        assert s.get(ArrivalPatient, arr_id).arrival_status == "active"


def test_companions_fallback_from_arrivals(SL):
    with SL() as s:
        p = Patient(full_name="قديم"); s.add(p); s.flush()
        a = ArrivalPatient(name="قديم", arrival_status="active"); s.add(a); s.flush()
        s.add(ArrivalCompanion(patient_id=a.id, name="زوجة قديم")); s.commit()
        pid = p.id
    assert ex.get_patient_companions(pid) == ["زوجة قديم"]


def test_pending_list_view_and_menu(SL):
    pid, _ = _seed(SL)
    from modules.general_services.departures.views import build_departures_menu, build_pending_exits
    _, kb = build_departures_menu()
    assert not any(b.callback_data == "gsd:pending" for row in kb.inline_keyboard for b in row)
    ex.apply_exit(pid, "deceased", "2026-12-11", [])
    _, kb = build_departures_menu()
    assert any(b.callback_data == "gsd:pending" for row in kb.inline_keyboard for b in row)
    text, kb = build_pending_exits()
    btns = [b for row in kb.inline_keyboard for b in row]
    assert btns[0].callback_data == f"gsd:pend:{pid}" and btns[0].text.startswith("🕊️")


class _Q:
    def __init__(self, data):
        self.data = data
        self.from_user = SimpleNamespace(id=1)
        self.edits = []

    async def answer(self, *a, **k):
        pass

    async def edit_message_text(self, text, reply_markup=None, **k):
        self.edits.append((text, reply_markup))


def _cbs(markup):
    return [b.callback_data for row in markup.inline_keyboard for b in row]


def test_admin_wizard_end_to_end(SL, monkeypatch):
    pid, _ = _seed(SL)
    import bot.handlers.admin.admin_patient_exit as w
    monkeypatch.setattr("bot.handlers.admin.decorators.is_admin", lambda uid: True, raising=False)
    published = []

    async def fake_pub(bot, result, by_id, by_name):
        published.append(result["name"])
    monkeypatch.setattr(w, "_publish_travel", fake_pub)

    ctx = SimpleNamespace(user_data={}, bot=None)
    user = SimpleNamespace(id=1, full_name="أدمن")

    async def press(data):
        q = _Q(data)
        upd = SimpleNamespace(callback_query=q, effective_user=user, message=None)
        await w.handle_callback.__wrapped__(upd, ctx) if hasattr(w.handle_callback, "__wrapped__") \
            else await w.handle_callback(upd, ctx)
        return q.edits[-1] if q.edits else None

    async def run():
        t, kb = await press(f"pex:start:{pid}:0")
        assert "pex:type:traveled" in _cbs(kb)
        t, kb = await press("pex:type:traveled")
        assert "pex:date:0" in _cbs(kb)
        t, kb = await press("pex:date:0")
        assert "pex:c:0" in _cbs(kb) and "✅ أم سعيد" in [b.text for r in kb.inline_keyboard for b in r]
        t, kb = await press("pex:c:1")          # أخو سعيد باقٍ
        t, kb = await press("pex:cdone")
        assert "pex:skipnote" in _cbs(kb)
        t, kb = await press("pex:skipnote")
        assert "pex:go" in _cbs(kb) and "أم سعيد" in t and "أخو سعيد" not in t
        t, kb = await press("pex:go")
        assert "تم التسجيل" in t
    asyncio.run(run())

    assert published == ["سعيد علي"]
    assert "_pex" not in ctx.user_data
    with SL() as s:
        p = s.get(Patient, pid)
        assert p.exit_type == "traveled" and json.loads(p.exit_companions) == ["أم سعيد"]


def test_deceased_not_published(SL, monkeypatch):
    pid, _ = _seed(SL)
    import bot.handlers.admin.admin_patient_exit as w
    called = []

    async def fake_pub(*a, **k):
        called.append(1)
    monkeypatch.setattr(w, "_publish_travel", fake_pub)
    ctx = SimpleNamespace(user_data={"_pex": {"id": pid, "name": "سعيد علي", "page": 0,
                                              "companions": [], "sel": [], "exit_type": "deceased",
                                              "exit_date": "2026-12-11", "note": ""}}, bot=None)
    q = _Q("pex:go")
    upd = SimpleNamespace(callback_query=q, effective_user=SimpleNamespace(id=1, full_name="أ"))
    asyncio.run(w._execute(q, ctx.user_data["_pex"], upd, ctx))
    assert called == [] and "تم التسجيل" in q.edits[-1][0]
