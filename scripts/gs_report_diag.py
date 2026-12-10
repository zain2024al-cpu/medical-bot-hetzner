"""
فحص قراءة فقط: لماذا يخرج تقرير الواصلين/المغادرين صفراً؟
لا يغيّر شيئاً في القاعدة ولا يطبع أسماء.

    venv/bin/python scripts/gs_report_diag.py
"""
import os
import sys
from collections import Counter
from datetime import date

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sqlalchemy import text  # noqa: E402

from db.session import DATABASE_PATH, engine  # noqa: E402

print("DB:", DATABASE_PATH)
with engine.connect() as c:
    for t in ("gs_arrival_batches", "gs_arrival_patients", "gs_arrival_companions",
              "gs_departure_records"):
        try:
            n = c.execute(text(f"SELECT COUNT(*) FROM {t}")).scalar()
        except Exception as exc:
            n = f"خطأ: {exc}"
        print(f"{t:28} {n}")

    print("\n— قيم arrival_date (الصيغة فقط، أكثر 10) —")
    rows = c.execute(text("SELECT arrival_date, created_at FROM gs_arrival_patients")).fetchall()
    shapes = Counter()
    for ad, _ in rows:
        s = (ad or "").strip()
        shapes["(فارغ)" if not s else "".join("9" if ch.isdigit() else ch for ch in s)] += 1
    for k, v in shapes.most_common(10):
        print(f"  {k!r}: {v}")
    print("  أمثلة:", [r[0] for r in rows[:5]])
    if rows:
        cs = [r[1] for r in rows if r[1]]
        print("  created_at من", min(cs), "إلى", max(cs))

    print("\n— المغادرة —")
    d = c.execute(text("SELECT departure_date, created_at FROM gs_departure_records")).fetchall()
    if d:
        print("  departure_date محفوظ في", sum(1 for r in d if r[0]), "من", len(d))
        cs = [r[1] for r in d if r[1]]
        print("  created_at من", min(cs), "إلى", max(cs))

from services.gs_movement_report import collect  # noqa: E402

print("\n— نتيجة التقرير —")
for label, (s, e) in {"كل الوقت": (date(2000, 1, 1), date(2100, 1, 1)),
                      "هذا الشهر": (date.today().replace(day=1), date.today())}.items():
    secs = collect("both", s, e)
    print(f"  {label}: " + " · ".join(f"{x.title}={x.total_patients}" for x in secs))

print("\n— توزيع تسجيل الواصلين حسب الدفعة —")
with engine.connect() as c:
    q = text("""
        SELECT p.batch_id, date(p.created_at) AS d, COUNT(*) AS n,
               SUM(CASE WHEN TRIM(COALESCE(p.arrival_date,''))='' THEN 1 ELSE 0 END) AS no_date
        FROM gs_arrival_patients p GROUP BY p.batch_id, d ORDER BY d""")
    for b, d, n, nd in c.execute(q):
        print(f"  دفعة {b}: سُجِّلت {d} (UTC) · {n} مريض · بلا تاريخ وصول: {nd}")
