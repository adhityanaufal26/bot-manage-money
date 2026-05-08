"""
Database handler untuk bot pencatatan keuangan.
Menggunakan SQLite agar data multi-user terpisah per user_id Telegram.
"""
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta
from typing import Optional

DB_PATH = "keuangan.db"

# Kategori default beserta emoji-nya
DEFAULT_CATEGORIES = {
    "expense": [
        ("makanan", "🍔"),
        ("transport", "🚗"),
        ("belanja", "🛒"),
        ("hiburan", "🎮"),
        ("tagihan", "💡"),
        ("kesehatan", "💊"),
        ("pendidikan", "📚"),
        ("lainnya", "📦"),
    ],
    "income": [
        ("gaji", "💼"),
        ("bonus", "🎁"),
        ("investasi", "📈"),
        ("lainnya", "💰"),
    ],
}


@contextmanager
def get_conn():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db():
    """Buat tabel-tabel yang dibutuhkan jika belum ada."""
    with get_conn() as conn:
        cur = conn.cursor()
        cur.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                user_id     INTEGER PRIMARY KEY,
                username    TEXT,
                created_at  TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS categories (
                id        INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id   INTEGER NOT NULL,
                name      TEXT NOT NULL,
                emoji     TEXT DEFAULT '📦',
                type      TEXT NOT NULL CHECK(type IN ('income','expense')),
                UNIQUE(user_id, name, type)
            );

            CREATE TABLE IF NOT EXISTS transactions (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id     INTEGER NOT NULL,
                type        TEXT NOT NULL CHECK(type IN ('income','expense')),
                item        TEXT NOT NULL,
                amount      INTEGER NOT NULL,
                category    TEXT,
                note        TEXT,
                created_at  TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS budgets (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id     INTEGER NOT NULL,
                category    TEXT NOT NULL,
                amount      INTEGER NOT NULL,
                period      TEXT NOT NULL DEFAULT 'monthly',
                UNIQUE(user_id, category, period)
            );

            CREATE INDEX IF NOT EXISTS idx_tx_user_date
                ON transactions(user_id, created_at);
            CREATE INDEX IF NOT EXISTS idx_tx_user_cat
                ON transactions(user_id, category);
            """
        )


def ensure_user(user_id: int, username: Optional[str] = None):
    """Daftar user jika belum ada, sekaligus seed kategori default."""
    with get_conn() as conn:
        cur = conn.cursor()
        row = cur.execute("SELECT user_id FROM users WHERE user_id = ?", (user_id,)).fetchone()
        if row:
            return False

        cur.execute(
            "INSERT INTO users (user_id, username, created_at) VALUES (?, ?, ?)",
            (user_id, username, datetime.now().isoformat(timespec="seconds")),
        )
        for tipe, items in DEFAULT_CATEGORIES.items():
            for name, emoji in items:
                cur.execute(
                    "INSERT OR IGNORE INTO categories (user_id, name, emoji, type) "
                    "VALUES (?,?,?,?)",
                    (user_id, name, emoji, tipe),
                )
        return True


# ---------- TRANSAKSI ----------
def add_transaction(
    user_id: int,
    tipe: str,
    item: str,
    amount: int,
    category: Optional[str] = None,
    note: Optional[str] = None,
) -> int:
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute(
            """INSERT INTO transactions
               (user_id, type, item, amount, category, note, created_at)
               VALUES (?,?,?,?,?,?,?)""",
            (
                user_id,
                tipe,
                item,
                amount,
                category,
                note,
                datetime.now().isoformat(timespec="seconds"),
            ),
        )
        return cur.lastrowid


def delete_transaction(user_id: int, tx_id: int) -> Optional[sqlite3.Row]:
    with get_conn() as conn:
        cur = conn.cursor()
        row = cur.execute(
            "SELECT * FROM transactions WHERE user_id = ? AND id = ?",
            (user_id, tx_id),
        ).fetchone()
        if not row:
            return None
        cur.execute("DELETE FROM transactions WHERE id = ?", (tx_id,))
        return row


def delete_last_transaction(user_id: int) -> Optional[sqlite3.Row]:
    with get_conn() as conn:
        cur = conn.cursor()
        row = cur.execute(
            "SELECT * FROM transactions WHERE user_id = ? ORDER BY id DESC LIMIT 1",
            (user_id,),
        ).fetchone()
        if not row:
            return None
        cur.execute("DELETE FROM transactions WHERE id = ?", (row["id"],))
        return row


def update_transaction(
    user_id: int,
    tx_id: int,
    item: Optional[str] = None,
    amount: Optional[int] = None,
    category: Optional[str] = None,
) -> bool:
    with get_conn() as conn:
        cur = conn.cursor()
        row = cur.execute(
            "SELECT id FROM transactions WHERE user_id = ? AND id = ?",
            (user_id, tx_id),
        ).fetchone()
        if not row:
            return False
        fields, values = [], []
        if item is not None:
            fields.append("item = ?"); values.append(item)
        if amount is not None:
            fields.append("amount = ?"); values.append(amount)
        if category is not None:
            fields.append("category = ?"); values.append(category)
        if not fields:
            return False
        values.extend([user_id, tx_id])
        cur.execute(
            f"UPDATE transactions SET {', '.join(fields)} "
            f"WHERE user_id = ? AND id = ?",
            values,
        )
        return True


def list_transactions(
    user_id: int,
    start: Optional[datetime] = None,
    end: Optional[datetime] = None,
    limit: Optional[int] = None,
) -> list[sqlite3.Row]:
    q = "SELECT * FROM transactions WHERE user_id = ?"
    params: list = [user_id]
    if start:
        q += " AND created_at >= ?"
        params.append(start.isoformat(timespec="seconds"))
    if end:
        q += " AND created_at <= ?"
        params.append(end.isoformat(timespec="seconds"))
    q += " ORDER BY created_at DESC"
    if limit:
        q += f" LIMIT {int(limit)}"
    with get_conn() as conn:
        return conn.execute(q, params).fetchall()


# ---------- RINGKASAN ----------
def summary(user_id: int, start: datetime, end: datetime) -> dict:
    with get_conn() as conn:
        rows = conn.execute(
            """SELECT type, COALESCE(SUM(amount),0) AS total
               FROM transactions
               WHERE user_id = ? AND created_at BETWEEN ? AND ?
               GROUP BY type""",
            (user_id, start.isoformat(), end.isoformat()),
        ).fetchall()
    result = {"income": 0, "expense": 0}
    for r in rows:
        result[r["type"]] = r["total"] or 0
    result["balance"] = result["income"] - result["expense"]
    return result


def summary_by_category(
    user_id: int, start: datetime, end: datetime, tipe: str = "expense"
) -> list[sqlite3.Row]:
    with get_conn() as conn:
        return conn.execute(
            """SELECT COALESCE(category, 'lainnya') AS category,
                      SUM(amount) AS total,
                      COUNT(*) AS n
               FROM transactions
               WHERE user_id = ? AND type = ?
                 AND created_at BETWEEN ? AND ?
               GROUP BY COALESCE(category, 'lainnya')
               ORDER BY total DESC""",
            (user_id, tipe, start.isoformat(), end.isoformat()),
        ).fetchall()


def summary_by_day(
    user_id: int, start: datetime, end: datetime, tipe: str = "expense"
) -> list[sqlite3.Row]:
    with get_conn() as conn:
        return conn.execute(
            """SELECT substr(created_at, 1, 10) AS day,
                      SUM(amount) AS total
               FROM transactions
               WHERE user_id = ? AND type = ?
                 AND created_at BETWEEN ? AND ?
               GROUP BY day
               ORDER BY day""",
            (user_id, tipe, start.isoformat(), end.isoformat()),
        ).fetchall()


def total_balance(user_id: int) -> int:
    with get_conn() as conn:
        row = conn.execute(
            """SELECT
                 COALESCE(SUM(CASE WHEN type='income' THEN amount ELSE 0 END), 0) -
                 COALESCE(SUM(CASE WHEN type='expense' THEN amount ELSE 0 END), 0)
                 AS saldo
               FROM transactions WHERE user_id = ?""",
            (user_id,),
        ).fetchone()
    return row["saldo"] or 0


# ---------- KATEGORI ----------
def list_categories(user_id: int, tipe: Optional[str] = None) -> list[sqlite3.Row]:
    q = "SELECT * FROM categories WHERE user_id = ?"
    params: list = [user_id]
    if tipe:
        q += " AND type = ?"
        params.append(tipe)
    q += " ORDER BY type, name"
    with get_conn() as conn:
        return conn.execute(q, params).fetchall()


def add_category(user_id: int, name: str, tipe: str, emoji: str = "📦") -> bool:
    try:
        with get_conn() as conn:
            conn.execute(
                "INSERT INTO categories (user_id, name, emoji, type) VALUES (?,?,?,?)",
                (user_id, name.lower(), emoji, tipe),
            )
        return True
    except sqlite3.IntegrityError:
        return False


def delete_category(user_id: int, name: str, tipe: str) -> bool:
    with get_conn() as conn:
        cur = conn.execute(
            "DELETE FROM categories WHERE user_id = ? AND name = ? AND type = ?",
            (user_id, name.lower(), tipe),
        )
        return cur.rowcount > 0


def find_category(user_id: int, name: str) -> Optional[sqlite3.Row]:
    """Cari kategori berdasarkan nama (case-insensitive, dari tipe apapun)."""
    with get_conn() as conn:
        return conn.execute(
            "SELECT * FROM categories WHERE user_id = ? AND LOWER(name) = LOWER(?) LIMIT 1",
            (user_id, name),
        ).fetchone()


# ---------- BUDGET ----------
def set_budget(user_id: int, category: str, amount: int, period: str = "monthly"):
    with get_conn() as conn:
        conn.execute(
            """INSERT INTO budgets (user_id, category, amount, period)
               VALUES (?,?,?,?)
               ON CONFLICT(user_id, category, period)
               DO UPDATE SET amount = excluded.amount""",
            (user_id, category.lower(), amount, period),
        )


def delete_budget(user_id: int, category: str, period: str = "monthly") -> bool:
    with get_conn() as conn:
        cur = conn.execute(
            "DELETE FROM budgets WHERE user_id = ? AND category = ? AND period = ?",
            (user_id, category.lower(), period),
        )
        return cur.rowcount > 0


def list_budgets(user_id: int) -> list[sqlite3.Row]:
    with get_conn() as conn:
        return conn.execute(
            "SELECT * FROM budgets WHERE user_id = ? ORDER BY category",
            (user_id,),
        ).fetchall()


def get_budget(user_id: int, category: str, period: str = "monthly") -> Optional[sqlite3.Row]:
    with get_conn() as conn:
        return conn.execute(
            "SELECT * FROM budgets WHERE user_id = ? AND category = ? AND period = ?",
            (user_id, category.lower(), period),
        ).fetchone()


def spent_in_period(user_id: int, category: str, start: datetime, end: datetime) -> int:
    with get_conn() as conn:
        row = conn.execute(
            """SELECT COALESCE(SUM(amount),0) AS total
               FROM transactions
               WHERE user_id = ? AND type = 'expense'
                 AND LOWER(category) = LOWER(?)
                 AND created_at BETWEEN ? AND ?""",
            (user_id, category, start.isoformat(), end.isoformat()),
        ).fetchone()
    return row["total"] or 0


# ---------- HELPER TANGGAL ----------
def month_range(dt: Optional[datetime] = None) -> tuple[datetime, datetime]:
    dt = dt or datetime.now()
    start = dt.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    if start.month == 12:
        end = start.replace(year=start.year + 1, month=1)
    else:
        end = start.replace(month=start.month + 1)
    end = end - timedelta(seconds=1)
    return start, end


def day_range(dt: Optional[datetime] = None) -> tuple[datetime, datetime]:
    dt = dt or datetime.now()
    start = dt.replace(hour=0, minute=0, second=0, microsecond=0)
    end = start + timedelta(days=1, seconds=-1)
    return start, end


def week_range(dt: Optional[datetime] = None) -> tuple[datetime, datetime]:
    dt = dt or datetime.now()
    start = (dt - timedelta(days=dt.weekday())).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    end = start + timedelta(days=7, seconds=-1)
    return start, end
