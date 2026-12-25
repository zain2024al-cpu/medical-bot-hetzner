"""فحص إعدادات البوت التجريبي قبل تشغيله بجانب الأساسي."""
import pytest

from scripts.check_test_settings import GROUPS, problems


@pytest.fixture
def dirs(tmp_path):
    test, prod = tmp_path / "test", tmp_path / "prod"
    (test / "config").mkdir(parents=True)
    prod.mkdir()
    (test / "config" / "settings.py").write_text('X = "-1002190577845"', encoding="utf-8")
    (prod / ".env").write_text("BOT_TOKEN=real\nREPORTS_GROUP_ID=-1001111111111\n", encoding="utf-8")
    good = {"BOT_TOKEN": "t", "DATABASE_PATH": (test / "db" / "t.db").as_posix(),
            "BOT_INSTANCE_LOCKFILE": "/tmp/t.lock", "MINIAPP_TESTERS": "5", **{g: "-1009999999999" for g in GROUPS}}

    def check(**over):
        (test / "config.env").write_text("".join(f"{k}={v}\n" for k, v in {**good, **over}.items()), encoding="utf-8")
        return problems(test, prod)
    return check, prod


def test_test_settings_pass(dirs):
    assert dirs[0]() == []


@pytest.mark.parametrize("over", [
    {"BOT_TOKEN": "real"}, {"BOT_TOKEN": ""},
    {"REPORTS_GROUP_ID": "-1001111111111"},            # مجموعة البوت الأساسي
    {"CHENNAI_REPORTS_GROUP_ID": "-1002190577845"},    # رقم افتراضي في الكود
    {"GS_ARRIVALS_GROUP_ID": ""},                      # ناقص ⇒ يعمل الافتراضي الحقيقي
    {"DATABASE_PATH": "/home/x/medical-bot-hetzner/db/medical_reports.db"}, {"DATABASE_PATH": ""},
    {"MINIAPP_TESTERS": ""}, {"MINIAPP_TESTERS": "*"}, {"BOT_INSTANCE_LOCKFILE": ""},
    {"BACKUP_EMAIL_TO": "a@b.c"}])
def test_real_or_missing_settings_are_refused(dirs, over):
    assert len(dirs[0](**over)) == 1


def test_unreadable_production_settings_stop_the_start(dirs):
    (dirs[1] / ".env").unlink()
    assert dirs[0]()
