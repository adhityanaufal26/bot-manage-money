"""
Pembuat grafik (pie & bar) untuk rekap keuangan.
Output: file PNG siap dikirim lewat Telegram.
"""
import os
import tempfile
from datetime import datetime

import matplotlib
matplotlib.use("Agg")  # non-interactive backend (aman untuk server)
import matplotlib.pyplot as plt

CHART_DIR = "charts_tmp"
os.makedirs(CHART_DIR, exist_ok=True)


def _tmp_file(prefix: str) -> str:
    fd, path = tempfile.mkstemp(prefix=f"{prefix}_", suffix=".png", dir=CHART_DIR)
    os.close(fd)
    return path


def pie_by_category(rows, title: str = "Pengeluaran per Kategori") -> str:
    """rows: list of dict-like dengan keys 'category', 'total'."""
    labels = [r["category"] for r in rows]
    sizes = [r["total"] for r in rows]

    fig, ax = plt.subplots(figsize=(7, 7))
    colors = plt.cm.Set3.colors
    wedges, texts, autotexts = ax.pie(
        sizes,
        labels=labels,
        autopct=lambda p: f"{p:.1f}%\nRp{int(p/100*sum(sizes)):,}",
        startangle=90,
        colors=colors,
        textprops={"fontsize": 9},
    )
    for t in autotexts:
        t.set_fontsize(8)
    ax.set_title(title, fontsize=13, fontweight="bold", pad=15)
    ax.axis("equal")

    path = _tmp_file("pie")
    fig.tight_layout()
    fig.savefig(path, dpi=120, bbox_inches="tight")
    plt.close(fig)
    return path


def bar_by_day(rows, title: str = "Pengeluaran Harian") -> str:
    """rows: list of dict-like dengan keys 'day', 'total'."""
    days = [r["day"][5:] for r in rows]  # potong tahun biar ringkas
    totals = [r["total"] for r in rows]

    fig, ax = plt.subplots(figsize=(10, 5))
    bars = ax.bar(days, totals, color="#4C9AFF", edgecolor="#1E5FBF")
    ax.set_title(title, fontsize=13, fontweight="bold", pad=15)
    ax.set_ylabel("Rupiah")
    ax.set_xlabel("Tanggal")
    ax.tick_params(axis="x", rotation=45)
    ax.grid(axis="y", linestyle="--", alpha=0.5)

    for b, val in zip(bars, totals):
        ax.text(
            b.get_x() + b.get_width() / 2,
            b.get_height(),
            f"{val/1000:.0f}k",
            ha="center",
            va="bottom",
            fontsize=8,
        )

    path = _tmp_file("bar")
    fig.tight_layout()
    fig.savefig(path, dpi=120, bbox_inches="tight")
    plt.close(fig)
    return path


def bar_income_vs_expense(income: int, expense: int, title: str = "Income vs Expense") -> str:
    fig, ax = plt.subplots(figsize=(6, 5))
    labels = ["Pemasukan", "Pengeluaran"]
    values = [income, expense]
    colors = ["#36B37E", "#FF5630"]
    bars = ax.bar(labels, values, color=colors)
    ax.set_title(title, fontsize=13, fontweight="bold", pad=15)
    ax.set_ylabel("Rupiah")
    ax.grid(axis="y", linestyle="--", alpha=0.5)
    for b, val in zip(bars, values):
        ax.text(
            b.get_x() + b.get_width() / 2,
            b.get_height(),
            f"Rp{val:,}",
            ha="center",
            va="bottom",
            fontsize=9,
            fontweight="bold",
        )
    path = _tmp_file("ie")
    fig.tight_layout()
    fig.savefig(path, dpi=120, bbox_inches="tight")
    plt.close(fig)
    return path


def cleanup_file(path: str):
    try:
        os.remove(path)
    except OSError:
        pass
