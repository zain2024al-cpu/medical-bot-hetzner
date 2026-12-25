"""فحص قبل تشغيل البوت التجريبي بجانب الأساسي: يرفض أي توكن أو مجموعة أو قاعدة بيانات حقيقية.

مجموعة ناقصة من الإعدادات خطأ أيضاً: config/settings.py يستعمل عندها رقم المجموعة الحقيقية.
الاستعمال: check_test_settings.py <مجلد التجريبي> <مجلد الأساسي>. لا يطبع أي سرّ.
"""
import re
import sys
from pathlib import Path

from dotenv import dotenv_values

GROUPS = ("REPORTS_GROUP_ID", "NOTIFICATIONS_GROUP_ID", "MEDICAL_REPORTS_GROUP_ID", "HEALTHCARE_GROUP_ID",
          "GENERAL_SERVICES_GROUP_ID", "GS_ARRIVALS_GROUP_ID", "RESIDENCY_GROUP_ID",
          "RESIDENCY_ISSUANCE_GROUP_ID", "CHENNAI_REPORTS_GROUP_ID")


def settings(folder: Path) -> dict:
    out = {}
    for name in (".env", "config.env"):
        if (folder / name).is_file():
            out.update({k: (v or "").strip() for k, v in dotenv_values(folder / name).items()})
    return out


def problems(test_dir: Path, prod_dir: Path) -> list[str]:
    test, prod = settings(test_dir), settings(prod_dir)
    code = (test_dir / "config" / "settings.py").read_text(encoding="utf-8")
    real = set(re.findall(r"-100\d{8,}", code)) | {prod.get(g) for g in GROUPS} - {None, ""}
    bad = []
    if not prod.get("BOT_TOKEN"):
        bad.append("cannot read the production settings to compare with")
    if not test.get("BOT_TOKEN") or test["BOT_TOKEN"] == prod.get("BOT_TOKEN"):
        bad.append("BOT_TOKEN is missing or is the production token")
    for g in GROUPS:
        if not test.get(g):
            bad.append(f"{g} is missing")
        elif test[g] in real:
            bad.append(f"{g} is a real group")
    db = test.get("DATABASE_PATH") or ""
    if not db or test_dir.resolve() not in Path(db).resolve().parents:
        bad.append("DATABASE_PATH is not inside the test folder")
    if not test.get("BOT_INSTANCE_LOCKFILE"):
        bad.append("BOT_INSTANCE_LOCKFILE is missing")
    if not test.get("MINIAPP_TESTERS") or test["MINIAPP_TESTERS"] == "*":
        bad.append("MINIAPP_TESTERS is open to everyone")
    if any(k.startswith("BACKUP_EMAIL") and v for k, v in test.items()):
        bad.append("backup email must not be set")
    return bad


if __name__ == "__main__":
    found = problems(Path(sys.argv[1]), Path(sys.argv[2]))
    print("\n".join("STOP: " + p for p in found) or "OK: test token, test groups, test database")
    sys.exit(1 if found else 0)
