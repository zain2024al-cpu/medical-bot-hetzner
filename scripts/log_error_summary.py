"""
ملخّص قراءة فقط لأخطاء البوت الحقيقية من سجل pm2 — ما واجهه المستخدمون فعلاً.

    venv/bin/python scripts/log_error_summary.py            # آخر 30 يوماً
    venv/bin/python scripts/log_error_summary.py 7          # آخر 7 أيام

يجمّع سطور ERROR المتشابهة (بعد إزالة الأرقام والآيديات) ويرتّبها بالتكرار،
ويسرد الأزرار التي ضُغطت بلا معالِج («Unhandled callback»)، وتنبيهات
شبكة أمان Markdown. لا يغيّر شيئاً ولا يطبع أسماء من خارج نصوص الأخطاء.
"""
import os
import re
import sys
from collections import Counter
from datetime import datetime, timedelta

LOG = os.path.expanduser("~/.pm2/logs/medbot-error.log")
days = int(sys.argv[1]) if len(sys.argv) > 1 else 30
since = datetime.now() - timedelta(days=days)
TS = re.compile(r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}),\d+ - (\w+) - (.*)$")

errors, unhandled, mdnet = Counter(), Counter(), Counter()
first_seen, last_seen = {}, {}
with open(LOG, encoding="utf-8", errors="replace") as fh:
    for line in fh:
        m = TS.match(line.rstrip("\n"))
        if not m:
            continue
        ts = datetime.strptime(m.group(1), "%Y-%m-%d %H:%M:%S")
        if ts < since:
            continue
        level, msg = m.group(2), m.group(3)
        if "Unhandled callback received:" in msg:
            unhandled[msg.split(":", 1)[1].strip()] += 1
            continue
        if "[md-net]" in msg and "رُفض" in msg:
            mdnet[re.sub(r"\(.*\)", "", msg)[:120]] += 1
            continue
        if level not in ("ERROR", "CRITICAL"):
            continue
        key = re.sub(r"\d{3,}", "N", msg)[:160]
        errors[key] += 1
        first_seen.setdefault(key, ts)
        last_seen[key] = ts

print(f"📅 آخر {days} يوماً — {sum(errors.values())} خطأ، {len(errors)} نوعاً\n")
print("— أكثر الأخطاء تكراراً —")
for k, n in errors.most_common(25):
    print(f"  {n:>4}×  [{first_seen[k]:%m-%d} → {last_seen[k]:%m-%d}]  {k}")
print("\n— أزرار ضُغطت بلا معالِج —")
for k, n in unhandled.most_common(20) or [("لا شيء", 0)]:
    print(f"  {n:>4}×  {k}")
print("\n— رسائل أنقذتها شبكة Markdown —")
for k, n in mdnet.most_common(20) or [("لا شيء", 0)]:
    print(f"  {n:>4}×  {k}")
