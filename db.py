"""
Bagian yang bertugas bicara dengan database (Neon = Postgres di internet).

Isi database:
  snapshot : 1 baris = hasil 1 keyword di 1 platform pada 1 hari (beserta tanggal & jam diambil)
  listing  : daftar produk/jasa yang ditemukan di snapshot itu (harga, terjual, link sumber, dst)

Jalankan  python db.py  untuk: membuat tabel, tes tulis-baca-hapus, dan melihat isi database.
"""
import os
import sys
from datetime import date, datetime, timedelta, timezone

import psycopg
from dotenv import load_dotenv
from psycopg.types.json import Jsonb

# WIB = UTC+7 sepanjang tahun (Indonesia tidak pakai jam musim panas), jadi cukup begini.
WIB = timezone(timedelta(hours=7))


class DbError(Exception):
    """Error dengan pesan ramah (bahasa Indonesia)."""


SKEMA = """
CREATE TABLE IF NOT EXISTS snapshot (
  id                  BIGSERIAL PRIMARY KEY,
  diambil_pada        TIMESTAMPTZ NOT NULL DEFAULT now(),   -- tanggal + jam saat data diambil
  tanggal             DATE NOT NULL,                        -- tanggal menurut WIB
  keyword             TEXT NOT NULL,
  platform            TEXT NOT NULL,
  total_layanan       NUMERIC,                              -- jumlah pesaing (sering kosong)
  total_layanan_url   TEXT,
  total_layanan_label TEXT NOT NULL CHECK (total_layanan_label IN ('data nyata', 'perkiraan')),
  judul_terlaris      JSONB NOT NULL DEFAULT '[]',
  ringkasan           TEXT,                                 -- selalu berlabel 'perkiraan'
  UNIQUE (tanggal, keyword, platform)                       -- 1 snapshot per keyword/platform/hari
);

CREATE TABLE IF NOT EXISTS listing (
  id              BIGSERIAL PRIMARY KEY,
  snapshot_id     BIGINT NOT NULL REFERENCES snapshot(id) ON DELETE CASCADE,
  judul           TEXT,
  harga           NUMERIC,
  harga_asli      NUMERIC,
  mata_uang       TEXT,
  jenis_harga     TEXT CHECK (jenis_harga IN ('tetap', 'mulai_dari', 'per_jam')),
  diskon_persen   NUMERIC,
  terjual         NUMERIC,
  rating          NUMERIC,
  jumlah_ulasan   NUMERIC,
  tanggal_listing DATE,
  sumber_url      TEXT,
  kutipan         TEXT,
  label           TEXT NOT NULL CHECK (label IN ('data nyata', 'perkiraan'))
);
CREATE INDEX IF NOT EXISTS listing_snapshot_idx ON listing (snapshot_id);

-- Catatan setiap pencarian Tavily / panggilan Gemini: untuk menghitung kredit & melihat error.
CREATE TABLE IF NOT EXISTS log_pemakaian (
  id       BIGSERIAL PRIMARY KEY,
  waktu    TIMESTAMPTZ NOT NULL DEFAULT now(),
  tanggal  DATE NOT NULL,                                    -- tanggal WIB
  layanan  TEXT NOT NULL CHECK (layanan IN ('tavily', 'gemini')),
  kredit   INT NOT NULL DEFAULT 0,                           -- kredit Tavily yang terpakai
  keyword  TEXT,
  platform TEXT,
  status   TEXT NOT NULL CHECK (status IN ('ok', 'gagal')),
  pesan    TEXT                                              -- isi error kalau gagal
);

-- Angka permintaan yang kamu isi sendiri (statistik pencarian Etsy-mu, eRank, Alura, dll). Bukan dari bot.
-- "sumber" wajib diisi: angka tanpa asal-usul tidak boleh masuk.
CREATE TABLE IF NOT EXISTS permintaan_manual (
  id          BIGSERIAL PRIMARY KEY,
  dibuat_pada TIMESTAMPTZ NOT NULL DEFAULT now(),
  tanggal     DATE NOT NULL,                                 -- tanggal data itu berlaku
  keyword     TEXT NOT NULL,
  platform    TEXT NOT NULL,
  nilai       NUMERIC NOT NULL CHECK (nilai >= 0),
  satuan      TEXT NOT NULL CHECK (btrim(satuan) <> ''),     -- mis. "pencarian/bulan" atau "indeks 0-100"
  sumber      TEXT NOT NULL CHECK (btrim(sumber) <> ''),     -- mis. "Etsy Shop Stats", "eRank"
  catatan     TEXT
);
CREATE INDEX IF NOT EXISTS permintaan_manual_idx ON permintaan_manual (keyword, platform, tanggal);

-- Listing teratas per keyword dari API resmi Etsy (data nyata). views & favorit KUMULATIF sejak listing dibuat:
-- yang berguna adalah selisihnya untuk listing yang sama (dihitung di hitung.py).
CREATE TABLE IF NOT EXISTS etsy_listing (
  id           BIGSERIAL PRIMARY KEY,
  diambil_pada TIMESTAMPTZ NOT NULL DEFAULT now(),
  tanggal      DATE NOT NULL,                                -- tanggal WIB
  keyword      TEXT NOT NULL,
  listing_id   BIGINT NOT NULL,
  judul        TEXT,
  url          TEXT,
  harga        NUMERIC,
  mata_uang    TEXT,
  views        INT CHECK (views >= 0),
  favorit      INT CHECK (favorit >= 0),
  UNIQUE (tanggal, keyword, listing_id)
);

-- Daftar keyword yang disimpan pengguna (seperti "Keyword List" di eRank) dan ringkasannya per hari (riwayat tren).
CREATE TABLE IF NOT EXISTS keyword_tersimpan (
  keyword     TEXT PRIMARY KEY,
  dibuat_pada TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS etsy_ringkasan (
  tanggal        DATE NOT NULL,                              -- tanggal WIB
  keyword        TEXT NOT NULL,
  total_listing  BIGINT,                                     -- persaingan: listing aktif yang cocok di seluruh Etsy
  views_per_hari NUMERIC,
  favorit_tengah NUMERIC,
  harga_tengah   NUMERIC,
  n_listing      INT,
  PRIMARY KEY (tanggal, keyword)
);

-- Kandidat keyword baru dari pencarian harian (belum tentu "naik": hanya disebut populer di sumbernya).
CREATE TABLE IF NOT EXISTS keyword_baru (
  id         BIGSERIAL PRIMARY KEY,
  tanggal    DATE NOT NULL,
  niche      TEXT NOT NULL,
  keyword    TEXT NOT NULL,
  sumber_url TEXT NOT NULL,
  kutipan    TEXT NOT NULL,
  label      TEXT NOT NULL DEFAULT 'perkiraan' CHECK (label IN ('data nyata', 'perkiraan')),
  UNIQUE (tanggal, keyword)
);
"""


def koneksi():
    """Buka koneksi ke Neon. URL-nya dibaca dari .env (rahasia, tidak pernah dicetak)."""
    load_dotenv()
    url = os.getenv("DATABASE_URL", "").strip()
    if not url.startswith("postgres"):
        raise DbError(
            "DATABASE_URL belum diisi di .env. Salin 'connection string' dari dashboard Neon "
            "(berawalan postgresql://) lalu tulis: DATABASE_URL=..."
        )
    try:
        # connect_timeout 30 detik: Neon gratis "tidur" saat sepi dan butuh beberapa detik untuk bangun.
        return psycopg.connect(url, connect_timeout=30)
    except psycopg.OperationalError as e:
        awal = str(e).strip().splitlines()[0][:150]
        raise DbError(f"Tidak bisa terhubung ke database. Periksa DATABASE_URL di .env.\n  Detail: {awal}")


def buat_tabel():
    with koneksi() as c:
        c.execute(SKEMA)


def _tanggal(teks):
    """Ubah 'YYYY-MM-DD' jadi tanggal; kalau formatnya aneh, jadi kosong (None)."""
    try:
        return date.fromisoformat(teks) if teks else None
    except (TypeError, ValueError):
        return None


def simpan(bersih):
    """
    Simpan hasil yang SUDAH diperiksa (keluaran gemini_client.periksa) sebagai snapshot hari ini.
    Kalau keyword+platform ini sudah disimpan hari ini, snapshot lamanya diganti (aman dijalankan ulang).
    Mengembalikan (id_snapshot, jumlah_listing).
    """
    sekarang = datetime.now(WIB)
    tl = bersih["total_layanan"]
    with koneksi() as c:  # semua perintah di bawah disimpan sekaligus, atau batal semua kalau ada error
        c.execute(
            "DELETE FROM snapshot WHERE tanggal = %s AND keyword = %s AND platform = %s",
            (sekarang.date(), bersih["keyword"], bersih["platform"]),
        )
        sid = c.execute(
            """INSERT INTO snapshot (diambil_pada, tanggal, keyword, platform, total_layanan,
                                     total_layanan_url, total_layanan_label, judul_terlaris, ringkasan)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) RETURNING id""",
            (sekarang, sekarang.date(), bersih["keyword"], bersih["platform"], tl["nilai"],
             tl["sumber_url"], tl["label"], Jsonb(bersih["judul_terlaris"]), bersih["ringkasan"]["teks"]),
        ).fetchone()[0]
        for x in bersih["listing"]:
            c.execute(
                """INSERT INTO listing (snapshot_id, judul, harga, harga_asli, mata_uang, jenis_harga,
                                        diskon_persen, terjual, rating, jumlah_ulasan, tanggal_listing,
                                        sumber_url, kutipan, label)
                   VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)""",
                (sid, x["judul"], x["harga"], x["harga_asli"], x["mata_uang"], x["jenis_harga"],
                 x["diskon_persen"], x["terjual"], x["rating"], x["jumlah_ulasan"],
                 _tanggal(x["tanggal_listing"]), x["sumber_url"], x["kutipan"], x["label"]),
            )
    return sid, len(bersih["listing"])


def hari_ini():
    return datetime.now(WIB).date()


def catat(layanan, kredit, keyword, platform, status, pesan=None):
    """Tulis 1 baris ke log_pemakaian."""
    with koneksi() as c:
        c.execute(
            "INSERT INTO log_pemakaian (tanggal, layanan, kredit, keyword, platform, status, pesan) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s)",
            (hari_ini(), layanan, kredit, keyword, platform, status, (pesan or "")[:500] or None),
        )


def kredit_tavily(sejak_awal_bulan):
    """Total kredit Tavily yang tercatat bot: hari ini, atau sejak tanggal 1 bulan ini."""
    awal = hari_ini().replace(day=1) if sejak_awal_bulan else hari_ini()
    with koneksi() as c:
        return int(c.execute(
            "SELECT coalesce(sum(kredit), 0) FROM log_pemakaian WHERE layanan = 'tavily' AND tanggal >= %s",
            (awal,),
        ).fetchone()[0])


def sudah_selesai_hari_ini(keyword, platform):
    """True kalau keyword+platform ini sudah berhasil diproses hari ini (supaya tidak membuang kredit)."""
    with koneksi() as c:
        return c.execute(
            """SELECT EXISTS (SELECT 1 FROM snapshot WHERE tanggal = %(t)s AND keyword = %(k)s AND platform = %(p)s)
                   OR EXISTS (SELECT 1 FROM log_pemakaian WHERE tanggal = %(t)s AND keyword = %(k)s
                              AND platform = %(p)s AND layanan = 'gemini' AND status = 'ok')""",
            {"t": hari_ini(), "k": keyword, "p": platform},
        ).fetchone()[0]


def simpan_etsy(keyword, daftar):
    """Simpan listing Etsy hari ini untuk satu keyword. Menjalankan ulang di hari yang sama MENGGANTI, tidak menggandakan."""
    hari = hari_ini()
    with koneksi() as c:
        c.execute("DELETE FROM etsy_listing WHERE tanggal = %s AND keyword = %s", (hari, keyword))
        with c.cursor() as cur:
            cur.executemany(
                "INSERT INTO etsy_listing (tanggal, keyword, listing_id, judul, url, harga, mata_uang, views, favorit) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT (tanggal, keyword, listing_id) DO NOTHING",
                [(hari, keyword, x["listing_id"], x["judul"], x["url"], x["harga"], x["mata_uang"], x["views"], x["favorit"])
                 for x in daftar])
    return len(daftar)


def daftar_keyword():
    with koneksi() as c:
        return [r[0] for r in c.execute("SELECT keyword FROM keyword_tersimpan ORDER BY dibuat_pada").fetchall()]


def simpan_keyword(keyword, maks):
    """Tambah ke daftar. Daftar yang penuh ditolak dengan pesan ramah; keyword yang sudah ada diabaikan."""
    with koneksi() as c:
        ada = c.execute("SELECT 1 FROM keyword_tersimpan WHERE keyword = %s", (keyword,)).fetchone()
        if not ada and c.execute("SELECT count(*) FROM keyword_tersimpan").fetchone()[0] >= maks:
            raise DbError(f"Daftar penuh ({maks} keyword). Hapus satu dulu.")
        c.execute("INSERT INTO keyword_tersimpan (keyword) VALUES (%s) ON CONFLICT DO NOTHING", (keyword,))


def hapus_keyword(daftar):
    with koneksi() as c:
        c.execute("DELETE FROM keyword_tersimpan WHERE keyword = ANY(%s)", (list(daftar),))


def simpan_ringkasan(keyword, r):
    """Simpan ringkasan hari ini (hasil hitung.ringkas_keyword). Menyimpan ulang di hari yang sama MENGGANTI."""
    with koneksi() as c:
        c.execute(
            """INSERT INTO etsy_ringkasan (tanggal, keyword, total_listing, views_per_hari, favorit_tengah, harga_tengah, n_listing)
               VALUES (%s, %s, %s, %s, %s, %s, %s)
               ON CONFLICT (tanggal, keyword) DO UPDATE SET total_listing = EXCLUDED.total_listing,
                 views_per_hari = EXCLUDED.views_per_hari, favorit_tengah = EXCLUDED.favorit_tengah,
                 harga_tengah = EXCLUDED.harga_tengah, n_listing = EXCLUDED.n_listing""",
            (hari_ini(), keyword, r["total"], r["views_per_hari"], r["favorit_tengah"], r["harga_tengah"], r["n"]))


def riwayat_ringkasan(keywords):
    """Semua ringkasan harian untuk keyword yang diminta: [(tanggal, keyword, total, views/hari, favorit, harga, n)]."""
    with koneksi() as c:
        return c.execute(
            "SELECT tanggal, keyword, total_listing, views_per_hari, favorit_tengah, harga_tengah, n_listing "
            "FROM etsy_ringkasan WHERE keyword = ANY(%s) ORDER BY tanggal", (list(keywords),)).fetchall()


def simpan_keyword_baru(niche, daftar):
    """Simpan kandidat keyword baru (yang sama di hari yang sama diabaikan)."""
    with koneksi() as c:
        for x in daftar:
            c.execute(
                "INSERT INTO keyword_baru (tanggal, niche, keyword, sumber_url, kutipan) VALUES (%s, %s, %s, %s, %s) "
                "ON CONFLICT (tanggal, keyword) DO NOTHING",
                (hari_ini(), niche, x["keyword"], x["sumber_url"], x["kutipan"]),
            )


def tambah_permintaan(tanggal, keyword, platform, nilai, satuan, sumber, catatan=None):
    """Simpan 1 angka permintaan manual. Sumber & satuan wajib; nilai tidak boleh negatif."""
    if not (sumber or "").strip() or not (satuan or "").strip():
        raise DbError("Sumber dan satuan wajib diisi: angka tanpa asal-usul tidak disimpan.")
    if nilai is None or nilai < 0:
        raise DbError("Angka tidak boleh kosong atau negatif.")
    with koneksi() as c:
        return c.execute(
            "INSERT INTO permintaan_manual (tanggal, keyword, platform, nilai, satuan, sumber, catatan) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING id",
            (tanggal, keyword, platform, nilai, satuan.strip(), sumber.strip(), (catatan or "").strip() or None),
        ).fetchone()[0]


def impor_permintaan(tanggal, platform, satuan, sumber, baris):
    """
    Simpan banyak angka sekaligus (dari CSV Alura/eRank, dll). `baris` = [{"keyword":..., "nilai":...}].
    Mengimpor ulang file yang sama di tanggal yang sama MENGGANTI angka lama, tidak menggandakan.
    """
    if not (sumber or "").strip() or not (satuan or "").strip():
        raise DbError("Sumber dan satuan wajib diisi: angka tanpa asal-usul tidak disimpan.")
    if not baris:
        raise DbError("Tidak ada baris valid untuk disimpan.")
    sumber, satuan = sumber.strip(), satuan.strip()
    with koneksi() as c:  # semua disimpan sekaligus, atau batal semua kalau ada error
        c.execute("DELETE FROM permintaan_manual WHERE tanggal = %s AND platform = %s AND satuan = %s AND sumber = %s "
                  "AND keyword = ANY(%s)", (tanggal, platform, satuan, sumber, [b["keyword"] for b in baris]))
        with c.cursor() as cur:
            cur.executemany(
                "INSERT INTO permintaan_manual (tanggal, keyword, platform, nilai, satuan, sumber, catatan) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s)",
                [(tanggal, b["keyword"], platform, b["nilai"], satuan, sumber, "impor CSV") for b in baris])
    return len(baris)


def hapus_permintaan(id_baris):
    with koneksi() as c:
        c.execute("DELETE FROM permintaan_manual WHERE id = %s", (id_baris,))


def lihat_isi(batas=10):
    """Daftar snapshot terbaru beserta jumlah listing-nya."""
    with koneksi() as c:
        return c.execute(
            """SELECT s.tanggal, to_char(s.diambil_pada AT TIME ZONE 'Asia/Jakarta', 'HH24:MI'),
                      s.platform, s.keyword, s.total_layanan, count(l.id)
               FROM snapshot s LEFT JOIN listing l ON l.snapshot_id = s.id
               GROUP BY s.id ORDER BY s.diambil_pada DESC LIMIT %s""",
            (batas,),
        ).fetchall()


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    try:
        buat_tabel()
        print("[1] Tabel snapshot & listing siap.")

        # [2] Tes tulis -> baca -> hapus dengan data palsu (keyword '__tes__'), supaya data asli tidak tercampur.
        contoh = {
            "keyword": "__tes__", "platform": "tes",
            "total_layanan": {"nilai": 123, "sumber_url": "https://contoh.com", "kutipan": "x", "label": "data nyata"},
            "listing": [{"judul": "Item tes", "harga": 9.5, "harga_asli": None, "mata_uang": "USD",
                         "jenis_harga": "tetap", "diskon_persen": None, "terjual": 7, "rating": None,
                         "jumlah_ulasan": None, "tanggal_listing": "2026-11-01", "sumber_url": "https://contoh.com",
                         "kutipan": "x", "label": "data nyata"}],
            "judul_terlaris": [], "ringkasan": {"teks": None, "label": "perkiraan"},
        }
        sid, n = simpan(contoh)
        sid2, _ = simpan(contoh)  # simpan lagi di hari yang sama harus MENGGANTI, bukan menggandakan
        with koneksi() as c:
            jumlah = c.execute("SELECT count(*) FROM snapshot WHERE keyword = '__tes__'").fetchone()[0]
            harga = c.execute("SELECT harga FROM listing WHERE snapshot_id = %s", (sid2,)).fetchone()[0]
            assert jumlah == 1 and float(harga) == 9.5, "tulis-baca tidak sesuai"
            c.execute("DELETE FROM snapshot WHERE keyword = '__tes__'")
        print("[2] Tes tulis-baca-hapus BERHASIL (simpan ulang di hari yang sama mengganti, tidak menggandakan).")

        baris = lihat_isi()
        print(f"[3] Isi database sekarang ({len(baris)} snapshot terbaru):")
        for tgl, jam, plat, kw, total, n_list in baris or []:
            print(f"    {tgl} {jam} WIB | {plat:7} | {kw:30} | total_layanan={total} | {n_list} listing")
        if not baris:
            print("    (masih kosong)")
    except DbError as e:
        sys.exit(f"\nGAGAL: {e}")
