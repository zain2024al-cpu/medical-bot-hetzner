# services/residency_report.py
# 🪪 تقرير الإقامات (للأدمن، من «🛠️ إدارة النظام») — PDF أو Excel.
#
# قرارات المالك (2026-12-11):
#   ١) الأعداد الأربعة **لقطة الآن** (من لا تجميد عليه فقط):
#        نشطة ACTIVE · معلّق انتهاء EXPIRY_PENDING · قيد الانتظار SUBMITTED
#        · تمديدات موثَّقة = من يقف الآن في ISSUED («توثيق التمديدات المصدره»)
#   ٢) الفترة المختارة تنطبق على:
#        • (لا تنطبق على شهور الانتهاء — انظر أدناه)
#        • من **دخل** «توثيق التمديدات» داخلها (من res_status_log)
#        • «الملغاة من كشف العمل» = من **جُمِّد (✈️ سافر)** داخلها، ويُقارَن
#          عددهم بعدد المغادرين (مرضى + مرافقين) من بوت المغادرة لنفس الفترة.
#
# ⚠️ «شهر انتهاء الإقامة» **لا يتبع الفترة** (قرار المالك 2026-12-11، بعد تقرير
# سنة 2026 خرج فيه فارغاً لأن الإقامات تنتهي في 2027): نافذة ثابتة = الشهر
# الحالي + 11 شهراً بعده (بتوقيت الهند). النشطة التي انتهى تاريخها قبل الشهر
# الحالي ولم تُنقَل لـ«معلّق انتهاء» تُعَدّ منفصلة (`active_overdue`).
# ⚠️ كل شخص (مريض أو مرافق) دورة حياة مستقلة في res_persons، لذا الأعداد
# **أشخاص** مع تفصيل مرضى/مرافقين (parent_id فارغ = مريض).
# ⚠️ expiry_date نصّ ISO "YYYY-MM-DD" (set_expiry_date / set_issuance_expiry).

from __future__ import annotations

import io
import logging
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

logger = logging.getLogger(__name__)

_IST = timedelta(hours=5, minutes=30)

ACTIVE, EXPIRY_PENDING, SUBMITTED, ISSUED = "ACTIVE", "EXPIRY_PENDING", "SUBMITTED", "ISSUED"
WAITING_ARRIVAL, LEGACY_PENDING = "WAITING_ARRIVAL", "LEGACY_PENDING"

# (الحالة، التسمية في التقرير) — بترتيب طلب المالك
MAIN_STATUSES = [
    (ACTIVE,         "حالات الإقامة النشطة (إقامات سارية)"),
    (EXPIRY_PENDING, "الحالات المعلّقة (انتهاء الإقامة)"),
    (SUBMITTED,      "تحت الإجراء (قيد الانتظار)"),
    (ISSUED,         "التمديدات الموثَّقة"),
]
OTHER_STATUSES = [
    (WAITING_ARRIVAL, "معلّق من الوصول"),
    (LEGACY_PENDING,  "معلّقات من الحالات السابقة"),
]

_MONTHS = ["", "يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو",
           "يوليو", "أغسطس", "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر"]


def month_label(y: int, m: int) -> str:
    return f"{_MONTHS[m]} {y}"


@dataclass
class Person:
    name: str
    is_companion: bool
    family: str            # اسم المريض الجذر (للمرافق) أو اسمه هو
    day: date | None = None

    @property
    def kind(self) -> str:
        return "مرافق" if self.is_companion else "مريض"


@dataclass
class Count:
    patients: int = 0
    companions: int = 0

    @property
    def total(self) -> int:
        return self.patients + self.companions

    def add(self, is_companion: bool) -> None:
        if is_companion:
            self.companions += 1
        else:
            self.patients += 1


@dataclass
class ResidencyReport:
    start: date
    end: date
    status_counts: dict[str, Count] = field(default_factory=dict)
    frozen_total: Count = field(default_factory=Count)
    expiring: list[Person] = field(default_factory=list)        # نشطة تنتهي خلال نافذة الـ12 شهراً
    expiry_from: date | None = None                              # بداية النافذة (أول الشهر الحالي)
    expiry_to: date | None = None                                # نهايتها (آخر الشهر الـ12)
    active_no_expiry: int = 0                                   # نشطة بلا تاريخ انتهاء
    active_overdue: int = 0                                     # نشطة انتهت قبل الشهر الحالي
    active_beyond: int = 0                                      # نشطة تنتهي بعد النافذة
    issued_in_period: list[Person] = field(default_factory=list)
    frozen_in_period: list[Person] = field(default_factory=list)
    departures_in_period: int = 0                               # مرضى + مرافقون

    def expiring_by_month(self) -> list[tuple[str, int, int]]:
        """[(الشهر، مرضى، مرافقون)] بالترتيب الزمني."""
        agg: dict[tuple[int, int], Count] = {}
        for p in self.expiring:
            agg.setdefault((p.day.year, p.day.month), Count()).add(p.is_companion)
        return [(month_label(y, m), c.patients, c.companions)
                for (y, m), c in sorted(agg.items())]

    @property
    def frozen_matches_departures(self) -> bool:
        return len(self.frozen_in_period) == self.departures_in_period


def _parse_day(text: str | None) -> date | None:
    s = (text or "").strip()
    if not s:
        return None
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y"):
        try:
            return datetime.strptime(s[:10], fmt).date()
        except ValueError:
            continue
    return None


def _local_day(dt: datetime | None) -> date | None:
    return (dt + _IST).date() if dt else None


EXPIRY_WINDOW_MONTHS = 12


def expiry_window(today: date) -> tuple[date, date]:
    """أول الشهر الحالي ← آخر يوم في الشهر الـ12 (الحالي محسوباً)."""
    import calendar
    k = today.year * 12 + (today.month - 1) + EXPIRY_WINDOW_MONTHS - 1
    y, m = k // 12, k % 12 + 1
    return today.replace(day=1), date(y, m, calendar.monthrange(y, m)[1])


def collect(start: date, end: date, today: date | None = None) -> ResidencyReport:
    from db.session import SessionLocal
    from db.models import ResidencyPerson, ResidencyStatusLog

    today = today or (datetime.utcnow() + _IST).date()
    w_from, w_to = expiry_window(today)
    rep = ResidencyReport(start=start, end=end, expiry_from=w_from, expiry_to=w_to,
                          status_counts={s: Count() for s, _ in MAIN_STATUSES + OTHER_STATUSES})

    with SessionLocal() as s:
        people = s.query(ResidencyPerson).all()
        names = {p.id: (p.name or "—").strip() for p in people}

        def person(p, day=None) -> Person:
            comp = bool(p.parent_id)
            return Person(name=names[p.id], is_companion=comp,
                          family=names.get(p.parent_id, "—") if comp else names[p.id], day=day)

        # آخر دخول لـISSUED لكل شخص
        issued_at: dict[int, datetime] = {}
        for log in (s.query(ResidencyStatusLog)
                    .filter(ResidencyStatusLog.new_status == ISSUED)):
            if log.created_at and (log.person_id not in issued_at
                                   or log.created_at > issued_at[log.person_id]):
                issued_at[log.person_id] = log.created_at

        for p in people:
            comp = bool(p.parent_id)
            if p.frozen_at is not None:
                rep.frozen_total.add(comp)
                d = _local_day(p.frozen_at)
                if d and start <= d <= end:
                    rep.frozen_in_period.append(person(p, d))
                continue

            if p.status in rep.status_counts:
                rep.status_counts[p.status].add(comp)

            if p.status == ACTIVE:
                exp = _parse_day(p.expiry_date)
                if exp is None:
                    rep.active_no_expiry += 1
                elif exp < w_from:
                    rep.active_overdue += 1
                elif exp > w_to:
                    rep.active_beyond += 1
                else:
                    rep.expiring.append(person(p, exp))

            if p.status == ISSUED:
                d = _local_day(issued_at.get(p.id))
                if d and start <= d <= end:
                    rep.issued_in_period.append(person(p, d))

    try:
        from services.gs_movement_report import collect_departures
        dep = collect_departures(start, end)
        rep.departures_in_period = dep.total_patients + dep.total_companions
    except Exception:
        logger.exception("[residency_report] departures count failed")

    key = lambda x: (x.day or date.min, x.family, x.is_companion, x.name)  # noqa: E731
    for lst in (rep.expiring, rep.issued_in_period, rep.frozen_in_period):
        lst.sort(key=key)
    return rep


def period_label(start: date, end: date) -> str:
    return start.isoformat() if start == end else f"من {start.isoformat()} إلى {end.isoformat()}"


def build_filename(start: date, end: date, ext: str) -> str:
    span = start.isoformat() if start == end else f"{start.isoformat()}_{end.isoformat()}"
    return f"تقرير_الإقامات_{span}.{ext}"


def _expiry_note(rep: ResidencyReport) -> str:
    """سطر الشرح تحت عنوان شهور الانتهاء — مشترك بين PDF وExcel."""
    parts = [f"الأشهر الـ{EXPIRY_WINDOW_MONTHS} القادمة"
             f" ({month_label(rep.expiry_from.year, rep.expiry_from.month)}"
             f" — {month_label(rep.expiry_to.year, rep.expiry_to.month)})،"
             f" بغضّ النظر عن الفترة المختارة"]
    if rep.active_overdue:
        parts.append(f"نشطة انتهى تاريخها ولم تُنقَل: {rep.active_overdue}")
    if rep.active_beyond:
        parts.append(f"تنتهي بعد ذلك: {rep.active_beyond}")
    if rep.active_no_expiry:
        parts.append(f"بلا تاريخ انتهاء مسجَّل: {rep.active_no_expiry}")
    return "  ·  ".join(parts)


def _match_note(rep: ResidencyReport) -> str:
    f, d = len(rep.frozen_in_period), rep.departures_in_period
    if f == d:
        return f"متطابق: الملغاة {f} = المغادرون {d}"
    return f"غير متطابق: الملغاة {f} ≠ المغادرون {d} (الفرق {abs(f - d)})"


# ─────────────────────────── جداول مشتركة ───────────────────────────

def _summary_rows(rep: ResidencyReport) -> list[list]:
    rows = []
    for st, label in MAIN_STATUSES:
        c = rep.status_counts[st]
        rows.append([label, c.patients, c.companions, c.total])
    return rows


def _other_rows(rep: ResidencyReport) -> list[list]:
    rows = []
    for st, label in OTHER_STATUSES:
        c = rep.status_counts[st]
        rows.append([label, c.patients, c.companions, c.total])
    f = rep.frozen_total
    rows.append(["مجمَّدون (سافروا) — كل الوقت", f.patients, f.companions, f.total])
    return rows


def _people_rows(people: list[Person], date_title: str) -> tuple[list[str], list[list]]:
    head = ["م", date_title, "الاسم", "الصفة", "المريض (للمرافق)"]
    rows = [[i, p.day.isoformat() if p.day else "—", p.name, p.kind,
             p.family if p.is_companion else "—"]
            for i, p in enumerate(people, start=1)]
    return head, rows


# ───────────────────────────── PDF ──────────────────────────────

def build_pdf(rep: ResidencyReport) -> io.BytesIO:
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER, TA_RIGHT
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import cm
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle

    from services.pdf_arabic import ar, ar_wrap, pick_font
    from services.gs_movement_report import _FONT_CANDIDATES, _FONT_BOLD_CANDIDATES

    FN = pick_font(_FONT_CANDIDATES)
    FB = pick_font(_FONT_BOLD_CANDIDATES, fallback=FN)
    page, margin = A4, 1.4 * cm
    W = page[0] - 2 * margin
    navy = colors.HexColor("#1F3864")

    head = ParagraphStyle("h", fontName=FB, fontSize=9.5, alignment=TA_CENTER, textColor=navy, leading=12)
    cell = ParagraphStyle("c", fontName=FN, fontSize=9, alignment=TA_CENTER, leading=12)
    cell_r = ParagraphStyle("cr", parent=cell, alignment=TA_RIGHT)
    cell_b = ParagraphStyle("cb", parent=cell, fontName=FB)
    ttl = ParagraphStyle("t", fontName=FB, fontSize=16, alignment=TA_CENTER, textColor=navy, leading=21)
    sub = ParagraphStyle("s", fontName=FN, fontSize=9.5, alignment=TA_CENTER,
                         textColor=colors.HexColor("#666666"), leading=13)
    h2 = ParagraphStyle("h2", fontName=FB, fontSize=12.5, alignment=TA_RIGHT, textColor=navy, leading=17)
    warn = ParagraphStyle("w", parent=sub, fontName=FB, textColor=colors.HexColor("#B00020"))
    ok = ParagraphStyle("o", parent=sub, fontName=FB, textColor=colors.HexColor("#1B7F3B"))

    def P(v, st=cell, width=None):
        # اللفّ قبل إعادة الترتيب — انظر gs_movement_report.P
        if width:
            return Paragraph(ar_wrap(str(v), st.fontName, st.fontSize, width - 10), st)
        return Paragraph(ar(str(v)), st)

    def table(headers, rows, shares, *, total_row=None, right_cols=()):
        widths = [W * s for s in shares]
        data = [list(reversed([P(h, head, w) for h, w in zip(headers, widths)]))]
        for r in rows:
            data.append(list(reversed([P(v, cell_r if i in right_cols else cell, widths[i])
                                       for i, v in enumerate(r)])))
        style = [
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#DCE6F1")),
            ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#9BA5B4")),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("TOPPADDING", (0, 0), (-1, -1), 3), ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ]
        if total_row is not None:
            data.append(list(reversed([P(v, cell_b, w) for v, w in zip(total_row, widths)])))
            style.append(("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#F2F6FC")))
        t = Table(data, colWidths=[W * s for s in reversed(shares)], hAlign="CENTER", repeatRows=1)
        t.setStyle(TableStyle(style))
        return t

    def section(title, note=None):
        story.extend([Spacer(1, 0.5 * cm), Paragraph(ar(title), h2)])
        if note:
            story.append(Paragraph(ar(note), sub))
        story.append(Spacer(1, 0.15 * cm))

    def people(lst, date_title):
        if not lst:
            story.append(Paragraph(ar("لا توجد حالات في هذه الفترة."), sub))
            return
        hd, rows = _people_rows(lst, date_title)
        story.append(table(hd, rows, [0.06, 0.15, 0.33, 0.12, 0.34], right_cols=(2, 4)))

    story = [
        Paragraph(ar("تقرير الإقامات"), ttl),
        Spacer(1, 0.15 * cm),
        Paragraph(ar(f"الفترة: {period_label(rep.start, rep.end)}"
                     f"  ·  تاريخ الإصدار: {date.today().isoformat()}"), sub),
    ]

    section("الوضع الحالي", "لقطة الآن — لا تشمل المجمَّدين (المسافرين)")
    cols = ["البند", "مرضى", "مرافقون", "الإجمالي"]
    story.append(table(cols, _summary_rows(rep), [0.52, 0.16, 0.16, 0.16]))
    story.append(Spacer(1, 0.25 * cm))
    story.append(table(cols, _other_rows(rep), [0.52, 0.16, 0.16, 0.16]))

    section("الحالات النشطة — شهر انتهاء الإقامة", _expiry_note(rep))
    by_month = rep.expiring_by_month()
    if by_month:
        story.append(table(["الشهر", "مرضى", "مرافقون", "الإجمالي"],
                           [[m, p, c, p + c] for m, p, c in by_month],
                           [0.40, 0.20, 0.20, 0.20],
                           total_row=["المجموع",
                                      sum(p for _, p, _ in by_month),
                                      sum(c for _, _, c in by_month),
                                      len(rep.expiring)]))
        story.append(Spacer(1, 0.25 * cm))
    if rep.expiring:
        people(rep.expiring, "تاريخ الانتهاء")
    else:
        story.append(Paragraph(ar("لا توجد إقامات نشطة تنتهي خلال هذه الأشهر."), sub))

    section("التمديدات الموثَّقة خلال الفترة",
            "من دخل «توثيق التمديدات المصدرة» خلال الفترة وما زال فيها")
    people(rep.issued_in_period, "تاريخ التوثيق")

    section("الحالات الملغاة من كشف العمل (سافروا)", "من جُمِّد خلال الفترة")
    story.append(Paragraph(ar(_match_note(rep)), ok if rep.frozen_matches_departures else warn))
    story.append(Spacer(1, 0.15 * cm))
    people(rep.frozen_in_period, "تاريخ الإلغاء")

    def _footer(canvas, doc_):
        canvas.saveState()
        canvas.setFont(FN, 8)
        canvas.setFillColor(colors.HexColor("#888888"))
        canvas.drawRightString(page[0] - margin, 0.7 * cm, ar(f"صفحة {doc_.page}"))
        canvas.restoreState()

    buf = io.BytesIO()
    SimpleDocTemplate(buf, pagesize=page, leftMargin=margin, rightMargin=margin,
                      topMargin=margin, bottomMargin=1.4 * cm,
                      title="تقرير الإقامات").build(story, onFirstPage=_footer, onLaterPages=_footer)
    buf.seek(0)
    return buf


# ───────────────────────────── Excel ─────────────────────────────

def build_excel(rep: ResidencyReport) -> io.BytesIO:
    """⚠️ النص **خام** — Excel يتولّى العربية بنفسه."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    thin = Side(style="thin", color="9BA5B4")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    center = Alignment(horizontal="center", vertical="center", wrap_text=True)
    right = Alignment(horizontal="right", vertical="center", wrap_text=True)
    hdr_fill = PatternFill("solid", fgColor="DCE6F1")
    period = f"الفترة: {period_label(rep.start, rep.end)}  ·  تاريخ الإصدار: {date.today().isoformat()}"

    wb = Workbook()
    wb.remove(wb.active)

    def sheet(name, ncols, subtitle, widths):
        ws = wb.create_sheet(name[:31])
        ws.sheet_view.rightToLeft = True
        for txt, f in (("تقرير الإقامات", Font(bold=True, size=14, color="1F3864")),
                       (subtitle, Font(size=9, color="666666"))):
            ws.append([txt])
            ws.merge_cells(start_row=ws.max_row, start_column=1, end_row=ws.max_row, end_column=ncols)
            ws.cell(row=ws.max_row, column=1).font = f
            ws.cell(row=ws.max_row, column=1).alignment = center
        ws.append([])
        for i, w in enumerate(widths, start=1):
            ws.column_dimensions[get_column_letter(i)].width = w
        return ws

    def put(ws, values, *, hdr=False, bold=False, right_cols=()):
        ws.append(values)
        for i, c in enumerate(ws[ws.max_row]):
            c.border = border
            c.alignment = right if i in right_cols else center
            if hdr:
                c.font, c.fill = Font(bold=True, color="1F3864"), hdr_fill
            elif bold:
                c.font = Font(bold=True)

    ws = sheet("الملخص", 4, period, [44, 12, 12, 12])
    cols = ["البند", "مرضى", "مرافقون", "الإجمالي"]
    put(ws, cols, hdr=True)
    for r in _summary_rows(rep):
        put(ws, r, right_cols=(0,))
    ws.append([])
    put(ws, cols, hdr=True)
    for r in _other_rows(rep):
        put(ws, r, right_cols=(0,))
    ws.append([])
    put(ws, ["شهر الانتهاء (النشطة) — الأشهر الـ12 القادمة", "مرضى", "مرافقون", "الإجمالي"], hdr=True)
    for m, p, c in rep.expiring_by_month():
        put(ws, [m, p, c, p + c], right_cols=(0,))
    for label, n in (("نشطة انتهى تاريخها ولم تُنقَل", rep.active_overdue),
                     ("نشطة تنتهي بعد الأشهر الـ12", rep.active_beyond),
                     ("نشطة بلا تاريخ انتهاء مسجَّل", rep.active_no_expiry)):
        if n:
            put(ws, [label, "", "", n], right_cols=(0,))
    ws.append([])
    put(ws, ["المقارنة مع المغادرين", "", "", ""], hdr=True)
    put(ws, ["الملغاة من كشف العمل (سافروا) في الفترة", "", "", len(rep.frozen_in_period)], right_cols=(0,))
    put(ws, ["المغادرون في الفترة (مرضى + مرافقون)", "", "", rep.departures_in_period], right_cols=(0,))
    put(ws, [_match_note(rep), "", "", ""], bold=True, right_cols=(0,))

    for title, lst, dt in (("تنتهي خلال 12 شهرا", rep.expiring, "تاريخ الانتهاء"),
                           ("تمديدات موثقة", rep.issued_in_period, "تاريخ التوثيق"),
                           ("الملغاة (سافروا)", rep.frozen_in_period, "تاريخ الإلغاء")):
        ws = sheet(title, 5, period, [6, 14, 30, 10, 30])
        hd, rows = _people_rows(lst, dt)
        put(ws, hd, hdr=True)
        for r in rows:
            put(ws, r, right_cols=(2, 4))
        ws.freeze_panes = "A5"
        if rows:
            ws.auto_filter.ref = f"A4:E{ws.max_row}"

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf
