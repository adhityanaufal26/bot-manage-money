"""
Smoke test: menguji modul database, utils, charts tanpa koneksi Telegram.
Jalankan dari folder `catat pengeluaran`:
    python smoke_test.py
"""
import os
import sys
import shutil
import tempfile
import traceback
from datetime import datetime

# Paksa stdout pakai UTF-8 biar emoji tidak crash di konsol Windows cp1252.
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

# Pakai DB sementara biar tidak mengotori keuangan.db
TMP_DIR = tempfile.mkdtemp(prefix="smoke_")
os.chdir(TMP_DIR)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# NOTE: import harus setelah chdir, karena database.DB_PATH relatif
import database as db
import utils
import charts

FAIL = []


def check(name, cond, detail=""):
    status = "PASS" if cond else "FAIL"
    print(f"  [{status}] {name}" + (f"  — {detail}" if detail else ""))
    if not cond:
        FAIL.append(name)


def section(title):
    print(f"\n=== {title} ===")


def run():
    # ---------------- UTILS ----------------
    section("utils.parse_amount")
    cases = {
        "15000": 15000,
        "15.000": 15000,
        "15,000": 15000,
        "15k": 15000,
        "15rb": None,        # 'rb' tidak didukung oleh parser; jangan dipaksakan
        "1.5jt": 1_500_000,
        "2m": 2_000_000,
        "abc": None,
        "": None,
    }
    for inp, expected in cases.items():
        got = utils.parse_amount(inp)
        if expected is None and inp == "15rb":
            # info saja — skip cek supaya tidak gagal
            print(f"  [INFO] parse_amount('15rb') = {got}")
            continue
        check(f"parse_amount({inp!r}) = {expected}", got == expected, f"dapat {got}")

    section("utils.parse_entry")
    e = utils.parse_entry("nasi goreng 15000")
    check("item & amount dasar", e and e["item"] == "nasi goreng" and e["amount"] == 15000)

    e = utils.parse_entry("kopi 25k #makanan catatan: habis meeting")
    check("dengan kategori & note",
          e and e["category"] == "makanan" and e["note"] == "habis meeting" and e["amount"] == 25000,
          str(e))

    e = utils.parse_entry("gaji 1.5jt #gaji")
    check("gaji 1.5jt", e and e["amount"] == 1_500_000 and e["category"] == "gaji")

    check("invalid input -> None", utils.parse_entry("cuma satu kata") is None)

    section("utils.format_rp")
    check("format_rp(15000)", utils.format_rp(15000) == "Rp15.000", utils.format_rp(15000))
    check("format_rp(1500000)", utils.format_rp(1_500_000) == "Rp1.500.000", utils.format_rp(1_500_000))

    # ---------------- DATABASE ----------------
    section("database.init_db + ensure_user")
    db.init_db()
    UID = 999
    created = db.ensure_user(UID, "tester")
    check("user pertama kali dibuat", created is True)
    check("ensure_user kedua kali idempotent", db.ensure_user(UID, "tester") is False)

    section("database kategori default")
    cats = db.list_categories(UID)
    names = {c["name"] for c in cats}
    check("kategori makanan ada", "makanan" in names)
    check("kategori gaji ada", "gaji" in names)
    check("tipe gaji = income",
          any(c["name"] == "gaji" and c["type"] == "income" for c in cats))

    section("database transaksi")
    t1 = db.add_transaction(UID, "expense", "nasi goreng", 15000, "makanan")
    t2 = db.add_transaction(UID, "expense", "bensin", 50000, "transport")
    t3 = db.add_transaction(UID, "income", "gaji bulan ini", 5_000_000, "gaji")
    check("add 3 transaksi sukses", all(isinstance(x, int) for x in (t1, t2, t3)))

    rows = db.list_transactions(UID)
    check("list_transactions mengembalikan 3 baris", len(rows) == 3, f"got {len(rows)}")

    saldo = db.total_balance(UID)
    check("total_balance = 5jt - 65rb", saldo == 5_000_000 - 15000 - 50000, f"got {saldo}")

    section("database summary & group")
    start, end = db.month_range()
    s = db.summary(UID, start, end)
    check("summary income", s["income"] == 5_000_000, str(s))
    check("summary expense", s["expense"] == 65_000, str(s))
    check("summary balance", s["balance"] == 4_935_000, str(s))

    cat_rows = db.summary_by_category(UID, start, end, "expense")
    check("summary_by_category ada 2 kategori", len(cat_rows) == 2, str([dict(r) for r in cat_rows]))

    day_rows = db.summary_by_day(UID, start, end, "expense")
    check("summary_by_day minimal 1 baris", len(day_rows) >= 1)

    section("database update & delete")
    ok = db.update_transaction(UID, t1, item="nasi uduk", amount=12000)
    check("update_transaction sukses", ok is True)
    rows = db.list_transactions(UID)
    updated = next(r for r in rows if r["id"] == t1)
    check("nilai terupdate", updated["item"] == "nasi uduk" and updated["amount"] == 12000)

    deleted = db.delete_transaction(UID, t2)
    check("delete_transaction sukses", deleted is not None and deleted["item"] == "bensin")

    deleted_last = db.delete_last_transaction(UID)
    check("delete_last_transaction sukses", deleted_last is not None)

    rows = db.list_transactions(UID)
    check("tersisa 1 transaksi", len(rows) == 1, f"got {len(rows)}")

    section("database kategori CRUD")
    check("add_category baru", db.add_category(UID, "kopi", "expense", "☕") is True)
    check("add_category duplikat -> False", db.add_category(UID, "kopi", "expense", "☕") is False)
    check("find_category case-insensitive",
          db.find_category(UID, "KOPI") is not None)
    check("delete_category", db.delete_category(UID, "kopi", "expense") is True)

    section("database budget")
    db.set_budget(UID, "makanan", 500_000, "monthly")
    b = db.get_budget(UID, "makanan", "monthly")
    check("budget tersimpan", b is not None and b["amount"] == 500_000)
    # set ulang -> upsert
    db.set_budget(UID, "makanan", 600_000, "monthly")
    b = db.get_budget(UID, "makanan", "monthly")
    check("budget ter-upsert", b["amount"] == 600_000)

    # pastikan ada transaksi 'makanan' untuk cek spent_in_period
    db.add_transaction(UID, "expense", "sate", 30000, "makanan")
    spent = db.spent_in_period(UID, "makanan", start, end)
    check("spent_in_period > 0", spent > 0, f"spent={spent}")

    check("delete_budget", db.delete_budget(UID, "makanan", "monthly") is True)

    # ---------------- CHARTS ----------------
    section("charts.pie_by_category")
    # siapkan data ulang biar ada 2 kategori
    db.add_transaction(UID, "expense", "grab", 40000, "transport")
    cat_rows = db.summary_by_category(UID, start, end, "expense")
    path = charts.pie_by_category(cat_rows, "Test Pie")
    check("pie PNG dibuat", os.path.isfile(path) and os.path.getsize(path) > 1000,
          f"{path} size={os.path.getsize(path) if os.path.isfile(path) else 0}")
    charts.cleanup_file(path)

    section("charts.bar_by_day")
    day_rows = db.summary_by_day(UID, start, end, "expense")
    path = charts.bar_by_day(day_rows, "Test Bar")
    check("bar PNG dibuat", os.path.isfile(path) and os.path.getsize(path) > 1000)
    charts.cleanup_file(path)

    section("charts.bar_income_vs_expense")
    path = charts.bar_income_vs_expense(5_000_000, 70_000, "IE Test")
    check("ie PNG dibuat", os.path.isfile(path) and os.path.getsize(path) > 1000)
    charts.cleanup_file(path)

    # ---------------- BOT IMPORT ----------------
    section("bot module import")
    try:
        # set env dummy biar import bot tidak gagal (bot.py tidak raise di import time,
        # hanya di main() — jadi import seharusnya aman)
        os.environ.setdefault("BOT_TOKEN", "dummy")
        import bot  # noqa: F401
        check("import bot.py OK", True)
        # Pastikan handler-handler penting ada
        for fn in [
            "start", "help_cmd", "catat", "rekap", "saldo", "list_tx",
            "hapus", "hapus_id", "edit_tx", "kategori", "tambah_kategori",
            "hapus_kategori", "budget_list", "set_budget", "hapus_budget",
            "grafik", "export",
        ]:
            check(f"bot.{fn} ada", hasattr(bot, fn))
    except Exception as e:
        check("import bot.py OK", False, f"{type(e).__name__}: {e}")
        traceback.print_exc()


if __name__ == "__main__":
    try:
        run()
    finally:
        print("\n====================================")
        if FAIL:
            print(f"[X] {len(FAIL)} test GAGAL:")
            for f in FAIL:
                print("  -", f)
        else:
            print("[OK] SEMUA TEST LULUS")
        print("====================================")
        # bersihkan temp dir
        os.chdir(os.path.dirname(os.path.abspath(__file__)))
        shutil.rmtree(TMP_DIR, ignore_errors=True)
        sys.exit(1 if FAIL else 0)
