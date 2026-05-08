"""
Bot Telegram pencatat keuangan (income & expense) multi-user.
Fitur:
  - Catat pemasukan & pengeluaran dengan format bebas
  - Parsing angka fleksibel (15000, 15rb, 15k, 1.5jt, dst)
  - Kategori via hashtag (#makanan, #gaji)
  - Rekap harian / mingguan / bulanan + total saldo
  - Grafik pie per kategori & bar harian
  - Budget per kategori + peringatan otomatis
  - Export CSV
"""
import os
import csv
import logging
from datetime import datetime
from typing import Optional

from dotenv import load_dotenv
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.constants import ParseMode
from telegram.ext import (
    ApplicationBuilder,
    CommandHandler,
    MessageHandler,
    CallbackQueryHandler,
    ContextTypes,
    filters,
)

import database as db
from charts import (
    pie_by_category,
    bar_by_day,
    bar_income_vs_expense,
    cleanup_file,
)
from utils import format_rp, parse_entry, parse_amount, parse_date, truncate

# ---------- SETUP ----------
load_dotenv()
BOT_TOKEN = os.getenv("BOT_TOKEN")

logging.basicConfig(
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger("catat-pengeluaran")

EXPORT_DIR = "exports"
os.makedirs(EXPORT_DIR, exist_ok=True)


# ---------- HELPERS ----------
def _register(update: Update):
    """Pastikan user terdaftar."""
    user = update.effective_user
    db.ensure_user(user.id, user.username)


async def _warn_budget(update: Update, user_id: int, category: Optional[str]):
    """Beri peringatan kalau pengeluaran kategori mendekati / melewati budget."""
    if not category:
        return
    budget = db.get_budget(user_id, category, "monthly")
    if not budget:
        return
    start, end = db.month_range()
    spent = db.spent_in_period(user_id, category, start, end)
    limit = budget["amount"]
    pct = (spent / limit * 100) if limit else 0
    if pct >= 100:
        await update.message.reply_text(
            f"🚨 *Budget {category} TERLAMPAUI!*\n"
            f"Terpakai: {format_rp(spent)} / {format_rp(limit)} ({pct:.0f}%)",
            parse_mode=ParseMode.MARKDOWN,
        )
    elif pct >= 80:
        await update.message.reply_text(
            f"⚠️ Budget *{category}* sudah {pct:.0f}% ({format_rp(spent)}/{format_rp(limit)}).",
            parse_mode=ParseMode.MARKDOWN,
        )


# ---------- COMMAND: START & HELP ----------
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    _register(update)
    nama = update.effective_user.first_name or "teman"
    pesan = (
        f"Halo *{nama}*! 👋\n\n"
        "Aku bot pencatat keuangan. Cukup kirim pesan seperti:\n"
        "• `nasi goreng 15000` → pengeluaran\n"
        "• `kopi 25k #makanan` → pakai kategori\n"
        "• `gaji 5jt #gaji` → pemasukan (kategori income)\n\n"
        "Ketik /help untuk daftar perintah lengkap."
    )
    await update.message.reply_text(pesan, parse_mode=ParseMode.MARKDOWN)


async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    _register(update)
    pesan = (
        "📖 *Daftar Perintah*\n\n"
        "*Input cepat:*\n"
        "`nasi padang 20000`\n"
        "`kopi 25k #makanan`\n"
        "`gaji 5jt #gaji`\n"
        "`bensin 50rb #transport catatan: isi full`\n\n"
        "*Transaksi:*\n"
        "/rekap `[harian|mingguan|bulanan]` - lihat ringkasan\n"
        "/saldo - saldo total (income − expense)\n"
        "/hapus - hapus transaksi terakhir\n"
        "/hapus\\_id `<id>` - hapus transaksi tertentu\n"
        "/edit `<id> <item baru> <harga>` - edit transaksi\n"
        "/list `[n]` - tampilkan n transaksi terakhir\n\n"
        "*Kategori:*\n"
        "/kategori - lihat semua kategori\n"
        "/tambah\\_kategori `<nama> <income|expense> [emoji]`\n"
        "/hapus\\_kategori `<nama> <income|expense>`\n\n"
        "*Budget bulanan:*\n"
        "/budget - lihat progress semua budget\n"
        "/set\\_budget `<kategori> <jumlah>` - set budget\n"
        "/hapus\\_budget `<kategori>` - hapus budget\n\n"
        "*Grafik & export:*\n"
        "/grafik `[pie|bar|ie]` - grafik bulan berjalan\n"
        "/export - unduh seluruh transaksi (CSV)"
    )
    await update.message.reply_text(pesan, parse_mode=ParseMode.MARKDOWN)


# ---------- INPUT BEBAS (catat transaksi) ----------
async def catat(update: Update, context: ContextTypes.DEFAULT_TYPE):
    _register(update)
    user_id = update.effective_user.id
    text = update.message.text

    parsed = parse_entry(text)
    if not parsed:
        await update.message.reply_text(
            "❌ Format tidak dikenal.\nContoh: `nasi goreng 15000` atau `kopi 25k #makanan`",
            parse_mode=ParseMode.MARKDOWN,
        )
        return

    # Tentukan income/expense dari kategori (kalau ada & cocok)
    tipe = "expense"
    category = parsed["category"]
    if category:
        cat_row = db.find_category(user_id, category)
        if cat_row:
            tipe = cat_row["type"]
        # kalau nama kategori belum ada, tetap expense (user bisa /tambah_kategori)

    tx_id = db.add_transaction(
        user_id=user_id,
        tipe=tipe,
        item=parsed["item"],
        amount=parsed["amount"],
        category=category,
        note=parsed["note"],
    )

    icon = "💰" if tipe == "income" else "💸"
    tag = f" #{category}" if category else ""
    note = f"\n📝 {parsed['note']}" if parsed["note"] else ""
    await update.message.reply_text(
        f"{icon} *Tercatat* (ID {tx_id})\n"
        f"{parsed['item']}{tag}\n"
        f"{format_rp(parsed['amount'])}{note}",
        parse_mode=ParseMode.MARKDOWN,
    )

    if tipe == "expense":
        await _warn_budget(update, user_id, category)


# ---------- REKAP ----------
def _range_from_arg(arg: str):
    arg = (arg or "bulanan").lower()
    if arg in ("harian", "hari", "today"):
        return db.day_range(), "Hari Ini"
    if arg in ("mingguan", "minggu", "week"):
        return db.week_range(), "Minggu Ini"
    return db.month_range(), "Bulan Ini"


async def rekap(update: Update, context: ContextTypes.DEFAULT_TYPE):
    _register(update)
    user_id = update.effective_user.id
    arg = context.args[0] if context.args else "bulanan"
    (start, end), label = _range_from_arg(arg)

    s = db.summary(user_id, start, end)
    if s["income"] == 0 and s["expense"] == 0:
        await update.message.reply_text(f"📭 Belum ada transaksi untuk periode *{label}*.",
                                        parse_mode=ParseMode.MARKDOWN)
        return

    by_cat = db.summary_by_category(user_id, start, end, "expense")

    lines = [f"📊 *Rekap {label}*", ""]
    lines.append(f"💰 Pemasukan  : {format_rp(s['income'])}")
    lines.append(f"💸 Pengeluaran: {format_rp(s['expense'])}")
    lines.append(f"🧮 Selisih    : {format_rp(s['balance'])}")

    if by_cat:
        lines.append("\n*Pengeluaran per Kategori:*")
        total_exp = s["expense"] or 1
        for r in by_cat:
            pct = r["total"] / total_exp * 100
            lines.append(
                f"• {r['category']:<12} {format_rp(r['total'])}  ({pct:.0f}%)"
            )

    await update.message.reply_text("\n".join(lines), parse_mode=ParseMode.MARKDOWN)


async def saldo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    _register(update)
    user_id = update.effective_user.id
    total = db.total_balance(user_id)
    emoji = "🟢" if total >= 0 else "🔴"
    await update.message.reply_text(
        f"{emoji} *Saldo kamu:* {format_rp(total)}",
        parse_mode=ParseMode.MARKDOWN,
    )


async def list_tx(update: Update, context: ContextTypes.DEFAULT_TYPE):
    _register(update)
    user_id = update.effective_user.id
    n = 10
    if context.args:
        try:
            n = max(1, min(50, int(context.args[0])))
        except ValueError:
            pass
    rows = db.list_transactions(user_id, limit=n)
    if not rows:
        await update.message.reply_text("📭 Belum ada transaksi.")
        return

    pesan = [f"🧾 *{len(rows)} transaksi terakhir*\n", "```text"]
    pesan.append(f"{'ID':<4}{'TGL':<7}{'ITEM':<14}{'KAT':<10}{'JUMLAH':>12}")
    pesan.append("-" * 48)
    for r in rows:
        tgl = r["created_at"][5:10]  # MM-DD
        sign = "+" if r["type"] == "income" else "-"
        pesan.append(
            f"{r['id']:<4}{tgl:<7}"
            f"{truncate(r['item'], 13):<14}"
            f"{truncate(r['category'] or '-', 9):<10}"
            f"{sign + format_rp(r['amount']):>12}"
        )
    pesan.append("```")
    await update.message.reply_text("\n".join(pesan), parse_mode=ParseMode.MARKDOWN)


# ---------- HAPUS & EDIT ----------
async def hapus(update: Update, context: ContextTypes.DEFAULT_TYPE):
    _register(update)
    user_id = update.effective_user.id
    row = db.delete_last_transaction(user_id)
    if not row:
        await update.message.reply_text("📭 Tidak ada transaksi untuk dihapus.")
        return
    await update.message.reply_text(
        f"🗑️ Dihapus (ID {row['id']}): {row['item']} — {format_rp(row['amount'])}"
    )


async def hapus_id(update: Update, context: ContextTypes.DEFAULT_TYPE):
    _register(update)
    user_id = update.effective_user.id
    if not context.args:
        await update.message.reply_text("Contoh: `/hapus_id 5`", parse_mode=ParseMode.MARKDOWN)
        return
    try:
        tx_id = int(context.args[0])
    except ValueError:
        await update.message.reply_text("❌ ID harus berupa angka.")
        return

    row = db.delete_transaction(user_id, tx_id)
    if not row:
        await update.message.reply_text(f"❌ Transaksi ID {tx_id} tidak ditemukan.")
        return
    await update.message.reply_text(
        f"🗑️ Dihapus (ID {row['id']}): {row['item']} — {format_rp(row['amount'])}"
    )


async def edit_tx(update: Update, context: ContextTypes.DEFAULT_TYPE):
    _register(update)
    user_id = update.effective_user.id
    if len(context.args) < 3:
        await update.message.reply_text(
            "Format: `/edit <id> <item baru> <harga>`\nContoh: `/edit 5 nasi uduk 12000`",
            parse_mode=ParseMode.MARKDOWN,
        )
        return
    try:
        tx_id = int(context.args[0])
    except ValueError:
        await update.message.reply_text("❌ ID harus berupa angka.")
        return

    amount = parse_amount(context.args[-1])
    if amount is None:
        await update.message.reply_text("❌ Nominal tidak valid.")
        return
    item = " ".join(context.args[1:-1])

    ok = db.update_transaction(user_id, tx_id, item=item, amount=amount)
    if not ok:
        await update.message.reply_text(f"❌ Transaksi ID {tx_id} tidak ditemukan.")
        return
    await update.message.reply_text(
        f"✏️ ID {tx_id} diperbarui: {item} — {format_rp(amount)}"
    )


# ---------- KATEGORI ----------
async def kategori(update: Update, context: ContextTypes.DEFAULT_TYPE):
    _register(update)
    user_id = update.effective_user.id
    rows = db.list_categories(user_id)
    if not rows:
        await update.message.reply_text("Belum ada kategori.")
        return

    inc = [r for r in rows if r["type"] == "income"]
    exp = [r for r in rows if r["type"] == "expense"]

    lines = ["🏷️ *Kategori Kamu*", ""]
    if inc:
        lines.append("*Pemasukan:*")
        for r in inc:
            lines.append(f"  {r['emoji']} {r['name']}")
    if exp:
        lines.append("\n*Pengeluaran:*")
        for r in exp:
            lines.append(f"  {r['emoji']} {r['name']}")
    await update.message.reply_text("\n".join(lines), parse_mode=ParseMode.MARKDOWN)


async def tambah_kategori(update: Update, context: ContextTypes.DEFAULT_TYPE):
    _register(update)
    user_id = update.effective_user.id
    if len(context.args) < 2:
        await update.message.reply_text(
            "Format: `/tambah_kategori <nama> <income|expense> [emoji]`\n"
            "Contoh: `/tambah_kategori kopi expense ☕`",
            parse_mode=ParseMode.MARKDOWN,
        )
        return
    name = context.args[0].lower()
    tipe = context.args[1].lower()
    emoji = context.args[2] if len(context.args) >= 3 else "📦"
    if tipe not in ("income", "expense"):
        await update.message.reply_text("❌ Tipe harus `income` atau `expense`.",
                                        parse_mode=ParseMode.MARKDOWN)
        return
    ok = db.add_category(user_id, name, tipe, emoji)
    if ok:
        await update.message.reply_text(f"✅ Kategori *{name}* ({tipe}) ditambahkan.",
                                        parse_mode=ParseMode.MARKDOWN)
    else:
        await update.message.reply_text("⚠️ Kategori itu sudah ada.")


async def hapus_kategori(update: Update, context: ContextTypes.DEFAULT_TYPE):
    _register(update)
    user_id = update.effective_user.id
    if len(context.args) < 2:
        await update.message.reply_text(
            "Format: `/hapus_kategori <nama> <income|expense>`",
            parse_mode=ParseMode.MARKDOWN,
        )
        return
    name, tipe = context.args[0].lower(), context.args[1].lower()
    if db.delete_category(user_id, name, tipe):
        await update.message.reply_text(f"🗑️ Kategori *{name}* dihapus.",
                                        parse_mode=ParseMode.MARKDOWN)
    else:
        await update.message.reply_text("❌ Kategori tidak ditemukan.")


# ---------- BUDGET ----------
async def budget_list(update: Update, context: ContextTypes.DEFAULT_TYPE):
    _register(update)
    user_id = update.effective_user.id
    rows = db.list_budgets(user_id)
    if not rows:
        await update.message.reply_text(
            "Belum ada budget. Set dengan `/set_budget <kategori> <jumlah>`",
            parse_mode=ParseMode.MARKDOWN,
        )
        return

    start, end = db.month_range()
    lines = ["💼 *Budget Bulan Ini*", ""]
    for b in rows:
        spent = db.spent_in_period(user_id, b["category"], start, end)
        limit = b["amount"]
        pct = (spent / limit * 100) if limit else 0
        bar_len = 10
        filled = min(bar_len, int(pct / 10))
        bar = "█" * filled + "░" * (bar_len - filled)
        status = "🚨" if pct >= 100 else ("⚠️" if pct >= 80 else "✅")
        lines.append(
            f"{status} *{b['category']}*\n"
            f"`{bar}` {pct:.0f}%\n"
            f"{format_rp(spent)} / {format_rp(limit)}"
        )
        lines.append("")
    await update.message.reply_text("\n".join(lines), parse_mode=ParseMode.MARKDOWN)


async def set_budget(update: Update, context: ContextTypes.DEFAULT_TYPE):
    _register(update)
    user_id = update.effective_user.id
    if len(context.args) < 2:
        await update.message.reply_text(
            "Format: `/set_budget <kategori> <jumlah>`\n"
            "Contoh: `/set_budget makanan 1jt`",
            parse_mode=ParseMode.MARKDOWN,
        )
        return
    kategori_nama = context.args[0].lower()
    amount = parse_amount(context.args[1])
    if amount is None or amount <= 0:
        await update.message.reply_text("❌ Jumlah tidak valid.")
        return
    db.set_budget(user_id, kategori_nama, amount, "monthly")
    await update.message.reply_text(
        f"✅ Budget *{kategori_nama}* diset {format_rp(amount)}/bulan.",
        parse_mode=ParseMode.MARKDOWN,
    )


async def hapus_budget(update: Update, context: ContextTypes.DEFAULT_TYPE):
    _register(update)
    user_id = update.effective_user.id
    if not context.args:
        await update.message.reply_text("Format: `/hapus_budget <kategori>`",
                                        parse_mode=ParseMode.MARKDOWN)
        return
    nama = context.args[0].lower()
    if db.delete_budget(user_id, nama, "monthly"):
        await update.message.reply_text(f"🗑️ Budget *{nama}* dihapus.",
                                        parse_mode=ParseMode.MARKDOWN)
    else:
        await update.message.reply_text("❌ Budget tidak ditemukan.")


# ---------- GRAFIK ----------
async def grafik(update: Update, context: ContextTypes.DEFAULT_TYPE):
    _register(update)
    user_id = update.effective_user.id
    mode = (context.args[0].lower() if context.args else "pie")
    start, end = db.month_range()

    path = None
    try:
        if mode == "bar":
            rows = db.summary_by_day(user_id, start, end, "expense")
            if not rows:
                await update.message.reply_text("📭 Belum ada data untuk grafik.")
                return
            path = bar_by_day(rows, title="Pengeluaran Harian (Bulan Ini)")
        elif mode == "ie":
            s = db.summary(user_id, start, end)
            if s["income"] == 0 and s["expense"] == 0:
                await update.message.reply_text("📭 Belum ada data untuk grafik.")
                return
            path = bar_income_vs_expense(s["income"], s["expense"],
                                         title="Pemasukan vs Pengeluaran (Bulan Ini)")
        else:  # pie default
            rows = db.summary_by_category(user_id, start, end, "expense")
            if not rows:
                await update.message.reply_text("📭 Belum ada pengeluaran bulan ini.")
                return
            path = pie_by_category(rows, title="Pengeluaran per Kategori (Bulan Ini)")

        with open(path, "rb") as f:
            await update.message.reply_photo(photo=f)
    finally:
        if path:
            cleanup_file(path)


# ---------- EXPORT ----------
async def export(update: Update, context: ContextTypes.DEFAULT_TYPE):
    _register(update)
    user_id = update.effective_user.id
    rows = db.list_transactions(user_id)
    if not rows:
        await update.message.reply_text("📭 Belum ada data untuk diekspor.")
        return

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    path = os.path.join(EXPORT_DIR, f"transaksi_{user_id}_{stamp}.csv")
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["id", "tanggal", "tipe", "item", "kategori", "jumlah", "catatan"])
        for r in rows:
            writer.writerow([
                r["id"], r["created_at"], r["type"],
                r["item"], r["category"] or "", r["amount"], r["note"] or "",
            ])

    with open(path, "rb") as f:
        await update.message.reply_document(document=f, filename=os.path.basename(path),
                                            caption=f"📎 {len(rows)} transaksi")


# ---------- ERROR HANDLER ----------
async def on_error(update: object, context: ContextTypes.DEFAULT_TYPE):
    logger.exception("Unhandled error", exc_info=context.error)
    if isinstance(update, Update) and update.effective_message:
        try:
            await update.effective_message.reply_text(
                "❌ Ups, terjadi kesalahan internal. Coba lagi ya."
            )
        except Exception:
            pass


# ---------- MAIN ----------
def main():
    if not BOT_TOKEN:
        raise SystemExit(
            "❌ BOT_TOKEN belum diset. Copy .env.example ke .env lalu isi token bot."
        )

    db.init_db()
    app = ApplicationBuilder().token(BOT_TOKEN).build()

    # Command handlers
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", help_cmd))

    app.add_handler(CommandHandler("rekap", rekap))
    app.add_handler(CommandHandler("saldo", saldo))
    app.add_handler(CommandHandler("list", list_tx))
    app.add_handler(CommandHandler("hapus", hapus))
    app.add_handler(CommandHandler("hapus_id", hapus_id))
    app.add_handler(CommandHandler("edit", edit_tx))

    app.add_handler(CommandHandler("kategori", kategori))
    app.add_handler(CommandHandler("tambah_kategori", tambah_kategori))
    app.add_handler(CommandHandler("hapus_kategori", hapus_kategori))

    app.add_handler(CommandHandler("budget", budget_list))
    app.add_handler(CommandHandler("set_budget", set_budget))
    app.add_handler(CommandHandler("hapus_budget", hapus_budget))

    app.add_handler(CommandHandler("grafik", grafik))
    app.add_handler(CommandHandler("export", export))

    # Input bebas terakhir
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, catat))

    app.add_error_handler(on_error)

    logger.info("Bot berjalan. Tekan Ctrl+C untuk berhenti.")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
