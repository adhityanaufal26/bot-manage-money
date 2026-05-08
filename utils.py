"""
Helper kecil untuk parsing input user dan formatting output.
"""
import re
from datetime import datetime
from typing import Optional


def format_rp(n: int) -> str:
    """Format angka ke Rupiah: 15000 -> 'Rp15.000'."""
    return f"Rp{n:,.0f}".replace(",", ".")


def parse_amount(s: str) -> Optional[int]:
    """
    Konversi string angka ke int.
    Mendukung format: '15000', '15.000', '15,000', '15k', '1.5jt', '2m'
    """
    s = s.strip().lower().replace(" ", "")
    if not s:
        return None

    multiplier = 1
    if s.endswith("k"):
        multiplier = 1_000
        s = s[:-1]
    elif s.endswith("jt") or s.endswith("m"):
        multiplier = 1_000_000
        s = s[:-2] if s.endswith("jt") else s[:-1]

    # hilangkan pemisah ribuan
    s = s.replace(".", "").replace(",", ".") if s.count(".") > 1 else s
    s = s.replace(",", "")
    # Kalau titik cuma 1 dan diikuti 3 digit -> pemisah ribuan
    if s.count(".") == 1 and len(s.split(".")[1]) == 3:
        s = s.replace(".", "")

    try:
        val = float(s)
        return int(val * multiplier)
    except ValueError:
        return None


CATEGORY_RE = re.compile(r"#(\w+)")


def parse_entry(text: str) -> Optional[dict]:
    """
    Parse pesan freeform:
        'Nasi goreng 15000'
        'Nasi goreng 15rb #makanan'
        'gaji 5jt #gaji'
        'kopi 25k #makanan catatan: habis rapat'
    Return dict {item, amount, category, note} atau None kalau gagal.
    """
    if not text:
        return None

    original = text.strip()

    # Ekstrak kategori (#nama) kalau ada
    category = None
    m = CATEGORY_RE.search(original)
    if m:
        category = m.group(1).lower()
        original = CATEGORY_RE.sub("", original).strip()

    # Pecah note (apa pun setelah "catatan:" atau ":")
    note = None
    if "catatan:" in original.lower():
        idx = original.lower().index("catatan:")
        note = original[idx + len("catatan:"):].strip()
        original = original[:idx].strip()

    tokens = original.split()
    if len(tokens) < 2:
        return None

    # token terakhir harus bisa jadi angka
    amount = parse_amount(tokens[-1])
    if amount is None or amount <= 0:
        return None

    item = " ".join(tokens[:-1]).strip()
    if not item:
        return None

    return {"item": item, "amount": amount, "category": category, "note": note}


def parse_date(s: str) -> Optional[datetime]:
    """Parse tanggal dengan beberapa format umum."""
    formats = ["%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%Y/%m/%d"]
    for fmt in formats:
        try:
            return datetime.strptime(s.strip(), fmt)
        except ValueError:
            continue
    return None


def truncate(s: str, n: int) -> str:
    s = str(s)
    return s if len(s) <= n else s[: n - 1] + "…"
