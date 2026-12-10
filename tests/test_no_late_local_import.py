"""
حارس ضد UnboundLocalError الناتج عن استيراد محلي متأخّر.

في بايثون، أي `from x import NAME` **داخل دالة** يجعل NAME متغيّراً محلياً في
كامل تلك الدالة — حتى في الأسطر التي تسبق سطر الاستيراد. فإن استُعمل NAME
قبل ذلك السطر (ولو كان مستورداً أعلى الملف) ينهار الاستدعاء بـ:
    UnboundLocalError: cannot access local variable 'NAME'

هذا العطب ظهر في موضعين حقيقيين (MAINTENANCE_LOG إدخال ١٥٠):
  - handle_stale_callback  → STATE_SELECT_DOCTOR  (كل زر قديم ينهار)
  - handle_user_approval   → datetime             (قبول أي مستخدم جديد ينهار)
ولا يكشفه أي اختبار عادي لأنه لا يقع إلا حين يُنفَّذ ذلك الفرع فعلاً.

الاختبار يحلّل كل ملفات المشروع بـast (بلا تشغيل) ويرفض أي دالة تستعمل اسماً
قبل سطر استيراده المحلي داخل الدالة نفسها.
"""

import ast
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCAN_DIRS = ("bot", "core", "shared", "modules", "services", "db", "config", "image_pipeline")
SKIP_PARTS = {"venv", "Archive", "_archive", "__pycache__", ".git"}
_SCOPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)


def _iter_own_nodes(node):
    """كل العُقد داخل الدالة دون النزول في دوال/أصناف متداخلة (لها نطاقها)."""
    for child in ast.iter_child_nodes(node):
        if isinstance(child, _SCOPES):
            continue
        yield child
        yield from _iter_own_nodes(child)


def _late_import_uses(path: pathlib.Path):
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    for fn in ast.walk(tree):
        if not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        first_import_line: dict[str, int] = {}
        for n in _iter_own_nodes(fn):
            if isinstance(n, (ast.Import, ast.ImportFrom)):
                for alias in n.names:
                    name = (alias.asname or alias.name).split(".")[0]
                    first_import_line.setdefault(name, n.lineno)
        if not first_import_line:
            continue
        for n in _iter_own_nodes(fn):
            if (
                isinstance(n, ast.Name)
                and isinstance(n.ctx, ast.Load)
                and n.id in first_import_line
                and n.lineno < first_import_line[n.id]
            ):
                yield (
                    f"{path.relative_to(ROOT)}:{n.lineno}  {fn.name}() يستعمل "
                    f"{n.id} قبل استيراده المحلي في السطر {first_import_line[n.id]}"
                )


def test_no_name_used_before_its_local_import():
    files = [ROOT / "app.py"]
    for d in SCAN_DIRS:
        files.extend((ROOT / d).rglob("*.py"))
    files = [f for f in files if f.exists() and not (SKIP_PARTS & set(f.parts))]
    assert len(files) > 100, "الفحص لم يجد ملفات المشروع — مسار الجذر خاطئ؟"

    problems = [p for f in files for p in _late_import_uses(f)]
    assert not problems, (
        "استيراد محلي متأخّر سيُسبّب UnboundLocalError وقت التشغيل:\n  "
        + "\n  ".join(problems)
        + "\nالحل: احذف الاستيراد المحلي واعتمد على استيراد أعلى الملف."
    )
