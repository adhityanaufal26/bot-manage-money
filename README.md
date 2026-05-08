# Catat Pengeluaran — Telegram Bot

Bot Telegram untuk mencatat **pemasukan & pengeluaran** pribadi. Multi-user (tiap user Telegram punya data terpisah), pakai SQLite, dilengkapi grafik, budget bulanan, dan export CSV.

## Fitur

- Input bebas: `nasi goreng 15000`, `kopi 25k #makanan`, `gaji 5jt #gaji`
- Parsing angka fleksibel: `15000`, `15rb`, `15k`, `1.5jt`, `2m`, `15.000`
- Kategori lewat hashtag `#nama`; income/expense otomatis dari tipe kategori
- Catatan tambahan: `... catatan: habis rapat`
- Rekap harian / mingguan / bulanan + saldo total
- Grafik pie per kategori, bar harian, income vs expense
- Budget per kategori + peringatan 80% / 100%
- Export seluruh transaksi ke CSV

## Setup

```bash
cd "catat pengeluaran"
pip install -r requirements.txt
copy .env.example .env         # Windows
# cp .env.example .env         # macOS/Linux
```

Edit `.env` dan isi token bot dari [@BotFather](https://t.me/BotFather):

```
BOT_TOKEN=123456:ABCDEF...
```

Jalankan:

```bash
python bot.py
```

## Perintah

| Perintah | Kegunaan |
|---|---|
| `/start`, `/help` | Bantuan |
| `/rekap [harian\|mingguan\|bulanan]` | Ringkasan periode |
| `/saldo` | Saldo total |
| `/list [n]` | n transaksi terakhir (default 10) |
| `/hapus` | Hapus transaksi terakhir |
| `/hapus_id <id>` | Hapus transaksi tertentu |
| `/edit <id> <item> <harga>` | Ubah transaksi |
| `/kategori` | Daftar kategori |
| `/tambah_kategori <nama> <income\|expense> [emoji]` | Buat kategori |
| `/hapus_kategori <nama> <income\|expense>` | Hapus kategori |
| `/budget` | Progress semua budget bulan ini |
| `/set_budget <kategori> <jumlah>` | Set budget bulanan |
| `/hapus_budget <kategori>` | Hapus budget |
| `/grafik [pie\|bar\|ie]` | Grafik bulan berjalan |
| `/export` | Unduh CSV |

## Struktur

```
catat pengeluaran/
├── bot.py           # handler Telegram
├── database.py      # skema & operasi SQLite
├── utils.py         # parsing input, format Rp
├── charts.py        # pembuat grafik PNG (matplotlib)
├── requirements.txt
├── .env.example
└── .gitignore
```

Data disimpan di `keuangan.db` (otomatis dibuat saat pertama jalan). File `.db`, `.env`, `exports/`, dan `charts_tmp/` sudah di-ignore oleh git.
