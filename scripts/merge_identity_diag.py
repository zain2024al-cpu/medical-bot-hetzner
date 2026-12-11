"""
فحص قراءة فقط لحالة دمج هويّة مستخدم غيّر رقمه/حسابه.

    venv/bin/python scripts/merge_identity_diag.py هاشم

يطبع كل صفّ في دليل المترجمين (translators) وكل حساب (users) يحتوي الاسم،
مع عدد السجلات المرتبطة بكل آيدي — لمعرفة: هل الدمج تمّ؟ وأي آيدي قديم وأيّها جديد.
لا يغيّر شيئاً.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy import text  # noqa: E402

from db.session import engine  # noqa: E402
from services.translator_merge_service import preview  # noqa: E402

if len(sys.argv) < 2:
    sys.exit("الاستعمال: venv/bin/python scripts/merge_identity_diag.py <جزء من الاسم>")
needle = f"%{sys.argv[1].strip()}%"

ids: set[int] = set()
with engine.connect() as c:
    print("— دليل المترجمين (translators) —")
    for tid, name in c.execute(text(
            "SELECT translator_id, name FROM translators WHERE name LIKE :n"), {"n": needle}):
        print(f"  آيدي {tid}: «{name}»")
        if tid:
            ids.add(int(tid))

    print("\n— الحسابات (users) —")
    for tg, fn, ap, ac, su, cr in c.execute(text(
            "SELECT tg_user_id, full_name, is_approved, is_active, is_suspended, created_at "
            "FROM users WHERE full_name LIKE :n OR first_name LIKE :n"), {"n": needle}):
        print(f"  آيدي {tg}: «{fn}» · معتمد={ap} · نشط={ac} · مجمَّد={su} · أُنشئ {cr}")
        if tg:
            ids.add(int(tg))

    # حساب كل آيدي في الدليل **بأيّ اسم كان** — اسم تيليجرام قد يكون لاتينياً
    print("\n— حسابات آيديات الدليل (بأي اسم تيليجرام) —")
    for i in sorted(ids):
        r = c.execute(text("SELECT full_name, username, is_approved, is_active, is_suspended, "
                           "created_at FROM users WHERE tg_user_id = :i"), {"i": i}).first()
        print(f"  آيدي {i}: " + (f"«{r[0]}» @{r[1]} · معتمد={r[2]} · نشط={r[3]} · مجمَّد={r[4]}"
                                f" · أُنشئ {r[5]}" if r else "لا حساب"))

    # الحساب الجديد قد يحمل اسماً لاتينياً فلا يطابق البحث — أحدث الحسابات
    print("\n— أحدث 8 حسابات أُنشئت (أي اسم) —")
    for tg, fn, un, ap, ac, cr in c.execute(text(
            "SELECT tg_user_id, full_name, username, is_approved, is_active, created_at "
            "FROM users ORDER BY created_at DESC LIMIT 8")):
        tag = "  ← في الدليل" if tg in ids else ""
        print(f"  آيدي {tg}: «{fn}» @{un} · معتمد={ap} · نشط={ac} · أُنشئ {cr}{tag}")

print("\n— السجلات المرتبطة بكل آيدي —")
ids = sorted(ids)
if len(ids) >= 2:
    p = preview(ids[0], ids[1])
    for i, key in ((ids[0], 0), (ids[1], 1)):
        rows = {t: v[key] for t, v in p["tables"].items() if v[key]}
        print(f"  آيدي {i}: {sum(rows.values())} صفّاً {rows}")
    print(f"  صلاحيات {ids[0]}: {p['mod_old']}")
    print(f"  صلاحيات {ids[1]}: {p['mod_new']}")
else:
    print("  آيدي واحد فقط ⇒ إمّا أن الدمج تمّ، أو أن الحساب الجديد لم يُسجَّل بعد.")
