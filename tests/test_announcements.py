"""📢 إعلان التحديثات: يصل مرة واحدة لكل مترجم فقط، ويُعاد لمن فشل إرساله."""
import asyncio

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import db.session as dbs
from db.models import Base, User
from services import announcements as an

TR, CH, ADM, RES, PEND = 11, 12, 13, 14, 15
MODS = {TR: ["user_reports"], CH: ["chennai_reports"], ADM: ["user_reports"],
        RES: ["residency"], PEND: ["user_reports"]}


@pytest.fixture
def SL(monkeypatch):
    eng = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(bind=eng)
    SL = sessionmaker(bind=eng)
    monkeypatch.setattr(dbs, "SessionLocal", SL)
    with SL() as s:
        for uid in (TR, CH, ADM, RES):
            s.add(User(tg_user_id=uid, full_name=str(uid), is_approved=True, is_active=True))
        s.add(User(tg_user_id=PEND, full_name="p", is_approved=False, is_active=True))
        s.commit()
    monkeypatch.setattr("bot.shared_auth.is_admin", lambda uid: uid == ADM)
    monkeypatch.setattr("core.access.access_service.get_user_modules", lambda uid: MODS.get(uid, []))
    return SL


class Bot:
    def __init__(self, fail=()):
        self.sent, self.fail = [], set(fail)

    async def send_message(self, uid, text, **k):
        if uid in self.fail:
            raise RuntimeError("blocked")
        self.sent.append((uid, text))


def test_sent_once_to_translators_only(SL):
    bot = Bot(fail={CH})
    r = asyncio.run(an.send_pending_announcements(bot, delay=0))
    assert [u for u, _ in bot.sent] == [TR]
    assert "🚀 ابدأ" in bot.sent[0][1] and "/start" not in bot.sent[0][1] and "الدوام" in bot.sent[0][1]
    assert r == {"2026-12-updates": 1}
    # إقلاع ثانٍ: لا تكرار لمن وصله، ويُعاد لمن فشل
    bot2 = Bot()
    asyncio.run(an.send_pending_announcements(bot2, delay=0))
    assert [u for u, _ in bot2.sent] == [CH]
    bot3 = Bot()
    asyncio.run(an.send_pending_announcements(bot3, delay=0))
    assert bot3.sent == []
