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
    r = ex.apply_exit(pid, "deceased", "2026-12-10", ["أم سعيد"], "رحلة 123", 7, "أدمن")
    assert r["residency_frozen"] == 2          # المريض + المرافقة المغادرة فقط
    with SL() as s:
        p = s.get(Patient, pid)
        assert p.archived_at and p.exit_type == "deceased" and p.exit_date == "2026-12-10"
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


def _frozen(SL):
    with SL() as s:
        return {r.name for r in s.query(ResidencyPerson) if r.frozen_at}


def test_traveler_stays_visible_and_leaves_residency_only_when_documented(SL):
    from services.patients_service import get_archived_patients_count, get_patients_paginated_by_archive as lst
    pid, arr_id = _seed(SL)
    assert ex.apply_exit(pid, "traveled", "2026-12-10", ["أم سعيد"])["residency_frozen"] == 0
    with SL() as s:
        assert all(p.archived_at is None for p in s.query(Patient))   # لا يختفي أحد
    assert _frozen(SL) == set()                                       # ولا من الإقامات بعد
    assert [i["id"] for i in ex.pending_documentation()] == [pid]
    assert [p["id"] for p in lst(archived=True)[0]] == [pid] and get_archived_patients_count() == 1
    assert pid not in [p["id"] for p in lst()[0]]                     # لا يُسجَّل سفره مرتين

    ex.mark_documented(pid, 7)                                        # الخدمات وثّقت
    ex.mark_documented_by_arrival_ids([arr_id], 7)
    assert _frozen(SL) == {"سعيد علي", "أم سعيد"}                     # «أخو سعيد» باقٍ
    assert ex.pending_documentation() == []
    with SL() as s:
        assert all(p.archived_at is None for p in s.query(Patient))   # ما زال ظاهراً للجميع
    ex.revert_exit(pid)
    assert _frozen(SL) == set() and get_archived_patients_count() == 0


def test_departure_started_by_services_leaves_residency(SL):
    _, arr_id = _seed(SL)
    with SL() as s:
        s.add_all([ArrivalCompanion(patient_id=arr_id, name=n) for n in ("أم سعيد", "أخو سعيد")]); s.commit()
    assert ex.mark_documented_by_arrival_ids([arr_id]) == 0
    assert _frozen(SL) == {"سعيد علي", "أم سعيد", "أخو سعيد"}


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


def _press_factory(w, ctx, user):
    async def press(data):
        q = _Q(data)
        upd = SimpleNamespace(callback_query=q, effective_user=user, message=None)
        await w.handle_callback.__wrapped__(upd, ctx)
        return q.edits[-1] if q.edits else None
    return press


class _Msg:
    def __init__(self, text):
        self.text = text
        self.replies = []

    async def reply_text(self, text, reply_markup=None, **k):
        self.replies.append((text, reply_markup))


def _type(w, ctx, user, text):
    from telegram.ext import ApplicationHandlerStop
    m = _Msg(text)
    upd = SimpleNamespace(message=m, effective_user=user)
    try:
        asyncio.run(w.handle_text(upd, ctx))
    except ApplicationHandlerStop:
        pass
    return m.replies[-1]


def test_travel_plan_multi_patient_end_to_end(SL, monkeypatch):
    pid, _ = _seed(SL)
    with SL() as s:
        other = s.query(Patient).filter_by(full_name="مريض آخر").one().id
    import bot.handlers.admin.admin_patient_exit as w
    monkeypatch.setattr(w, "is_admin", lambda uid: True)
    published = []

    async def fake_pub(bot, st, by_id, by_name):
        published.append(w.build_travel_plan_body(st))
    monkeypatch.setattr(w, "_publish_travel", fake_pub)

    ctx = SimpleNamespace(user_data={}, bot=None)
    user = SimpleNamespace(id=1, full_name="أدمن")
    press = _press_factory(w, ctx, user)

    asyncio.run(press(f"pex:start:{pid}:0"))
    t, kb = asyncio.run(press("pex:type:traveled"))
    assert "pex:add:0" in _cbs(kb)                       # شاشة المسافرين
    asyncio.run(press("pex:add:0"))
    asyncio.run(press(f"pex:tog:{other}:0"))
    t, kb = asyncio.run(press("pex:addok"))
    assert "مريض آخر" in t
    t, kb = asyncio.run(press("pex:next"))
    assert "pex:date:0" in _cbs(kb)
    t, kb = _type(w, ctx, user, "20/12/2026")
    assert "من أين" in t
    t, kb = asyncio.run(press("pex:back"))               # رجوع ⇒ التاريخ
    assert "تاريخ الرحلة" in t
    _type(w, ctx, user, "20/12/2026")
    _type(w, ctx, user, "دلهي")
    t, kb = _type(w, ctx, user, "صنعاء")
    assert "pex:fset" in _cbs(kb)                        # ترانزيت
    _type(w, ctx, user, "عمّان — 3 ساعات")
    _type(w, ctx, user, "اليمنية IY 621")
    _type(w, ctx, user, "14:30")
    _type(w, ctx, user, "10:00")
    t, kb = _type(w, ctx, user, "30 كغ")
    assert "pex:c:0" in _cbs(kb) and "(سعيد علي)" in " ".join(
        b.text for r in kb.inline_keyboard for b in r)  # مرافقون مع اسم صاحبهم
    asyncio.run(press("pex:c:1"))
    asyncio.run(press("pex:next"))
    t, kb = asyncio.run(press("pex:skipnote"))
    assert "pex:go" in _cbs(kb) and "عمّان" in t
    t, kb = asyncio.run(press("pex:go"))
    assert "تم التسجيل" in t

    body = "\n".join(published[0])
    for frag in ("سعيد علي", "مريض آخر", "أم سعيد", "20/12/2026", "دلهي", "صنعاء",
                 "عمّان", "IY 621", "14:30", "10:00", "30 كغ"):
        assert frag in body, frag
    assert "أخو سعيد" not in body
    with SL() as s:
        for i in (pid, other):
            p = s.get(Patient, i)
            assert p.exit_type == "traveled" and p.exit_date == "2026-12-20"
            assert "دلهي" in p.exit_note and "نفس الرحلة" in p.exit_note
    assert len(ex.pending_documentation()) == 2


def test_transit_none_button_and_skip(SL, monkeypatch):
    pid, _ = _seed(SL)
    import bot.handlers.admin.admin_patient_exit as w
    monkeypatch.setattr(w, "is_admin", lambda uid: True)
    ctx = SimpleNamespace(user_data={}, bot=None)
    user = SimpleNamespace(id=1, full_name="أ")
    press = _press_factory(w, ctx, user)
    for d in (f"pex:start:{pid}:0", "pex:type:traveled", "pex:next", "pex:date:0"):
        asyncio.run(press(d))
    _type(w, ctx, user, "دلهي"); _type(w, ctx, user, "عدن")
    asyncio.run(press("pex:fset"))
    assert ctx.user_data["_pex"]["flight"]["transit"] == "بدون ترانزيت"
    t, kb = asyncio.run(press("pex:fskip"))              # تخطي الطيران
    assert "وقت إقلاع" in t and "airline" not in ctx.user_data["_pex"]["flight"]


def test_deceased_not_published(SL, monkeypatch):
    pid, _ = _seed(SL)
    import bot.handlers.admin.admin_patient_exit as w
    called = []

    async def fake_pub(*a, **k):
        called.append(1)
    monkeypatch.setattr(w, "_publish_travel", fake_pub)
    ctx = SimpleNamespace(user_data={}, bot=None)
    press = _press_factory(w, ctx, SimpleNamespace(id=1, full_name="أ"))
    asyncio.run(press(f"pex:start:{pid}:0"))
    t, kb = asyncio.run(press("pex:type:deceased"))
    assert "تاريخ الوفاة" in t                           # لا شاشة مسافرين ولا رحلة
    asyncio.run(press("pex:date:0"))
    asyncio.run(press("pex:next"))
    asyncio.run(press("pex:skipnote"))
    t, kb = asyncio.run(press("pex:go"))
    assert called == [] and "تم التسجيل" in t
