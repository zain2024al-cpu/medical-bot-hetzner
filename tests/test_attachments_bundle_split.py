import io

from PIL import Image
from pypdf import PdfReader

from bot.handlers.admin.admin_patient_attachments_bundle import _merge_downloaded_pages


def _img(seed: int) -> bytes:
    import random
    rnd = random.Random(seed)
    im = Image.new("RGB", (300, 300))
    im.putdata([(rnd.randrange(256), rnd.randrange(256), rnd.randrange(256)) for _ in range(300 * 300)])
    buf = io.BytesIO(); im.save(buf, format="PNG")
    return buf.getvalue()


def test_bundle_splits_into_parts_under_limit():
    items = [({"id": i}, _img(i), True) for i in range(6)]
    one, _, _ = _merge_downloaded_pages(items[:1])
    single = len(one[0][0].getvalue())
    limit = int(single * 2.5)  # ~جزءان لكل جزء
    parts, total, failed = _merge_downloaded_pages(items, limit=limit)
    assert failed == [] and total == 6
    assert len(parts) == 3
    assert sum(p for _, p in parts) == 6
    for buf, pages in parts:
        assert len(buf.getvalue()) <= limit * 1.1
        assert len(PdfReader(buf).pages) == pages


def test_single_oversize_attachment_goes_to_leftovers():
    parts, total, failed = _merge_downloaded_pages([({"id": 1}, _img(1), True)], limit=100)
    assert parts == [] and total == 0 and failed == [{"id": 1}]


def test_small_bundle_stays_one_file():
    parts, total, _ = _merge_downloaded_pages([({"id": i}, _img(i), True) for i in range(3)])
    assert len(parts) == 1 and total == 3
