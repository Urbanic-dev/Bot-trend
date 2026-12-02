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

-- Keyword List (seperti eRank): beberapa daftar, tiap daftar punya catatan, tiap keyword di dalamnya juga.
-- Keyword yang sama boleh ada di beberapa daftar. Menghapus daftar ikut menghapus isinya.
CREATE TABLE IF NOT EXISTS daftar_keyword (
  id          BIGSERIAL PRIMARY KEY,
  nama        TEXT NOT NULL CHECK (btrim(nama) <> ''),
  catatan     TEXT,
  dibuat_pada TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (nama)
);
CREATE TABLE IF NOT EXISTS isi_daftar (
  daftar_id   BIGINT NOT NULL REFERENCES daftar_keyword(id) ON DELETE CASCADE,
  keyword     TEXT NOT NULL,
  catatan     TEXT,
  dibuat_pada TIMESTAMPTZ NOT NULL DEFAULT now(),
  PRIMARY KEY (daftar_id, keyword)
);
-- Migrasi satu kali dari tabel lama (satu daftar tanpa nama), lalu tabel lama dihapus.
DO $$ BEGIN
  IF to_regclass('keyword_tersimpan') IS NOT NULL THEN
    INSERT INTO daftar_keyword (nama) SELECT 'Daftar saya'
      WHERE EXISTS (SELECT 1 FROM keyword_tersimpan) AND NOT EXISTS (SELECT 1 FROM daftar_keyword);
    INSERT INTO isi_daftar (daftar_id, keyword, dibuat_pada)
      SELECT d.id, k.keyword, k.dibuat_pada FROM keyword_tersimpan k CROSS JOIN daftar_keyword d
      WHERE d.nama = 'Daftar saya' ON CONFLICT DO NOTHING;
    DROP TABLE keyword_tersimpan;
  END IF;
END $$;

-- Toko yang dipantau: satu "toko saya" (untuk Health Check dan Views Trend) dan beberapa pesaing.
-- Catatan harian memakai angka PUBLIK dari API Etsy (tanpa login). terjual & views bersifat kumulatif.
CREATE TABLE IF NOT EXISTS toko_pantau (
  shop_id     BIGINT PRIMARY KEY,
  nama        TEXT NOT NULL,
  peran       TEXT NOT NULL CHECK (peran IN ('saya', 'pesaing')),
  dibuat_pada TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX IF NOT EXISTS satu_toko_saya ON toko_pantau (peran) WHERE peran = 'saya';
CREATE TABLE IF NOT EXISTS toko_harian (
  tanggal               DATE NOT NULL,
  shop_id               BIGINT NOT NULL REFERENCES toko_pantau(shop_id) ON DELETE CASCADE,
  terjual               BIGINT,                              -- total terjual sepanjang masa
  ulasan                INT,
  favorit_toko          INT,
  listing_aktif         INT,
  views_total           BIGINT,                              -- jumlah views semua listing aktif (hanya "toko saya")
  favorit_listing_total BIGINT,
  PRIMARY KEY (tanggal, shop_id)
);

-- Ringkasan per hari tiap keyword (riwayat tren).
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
    """Semua keyword yang ada di daftar mana pun (tanpa kembar). Dipakai bot harian untuk menentukan apa yang diperbarui."""
    with koneksi() as c:
        return [r[0] for r in c.execute("SELECT keyword FROM isi_daftar GROUP BY keyword ORDER BY min(dibuat_pada)").fetchall()]


def daftar_semua():
    """[{id, nama, catatan, jumlah}] semua daftar, urut dibuat."""
    with koneksi() as c:
        return [{"id": i, "nama": n, "catatan": ct, "jumlah": j} for i, n, ct, j in c.execute(
            """SELECT d.id, d.nama, d.catatan, count(k.keyword) FROM daftar_keyword d
               LEFT JOIN isi_daftar k ON k.daftar_id = d.id GROUP BY d.id ORDER BY d.dibuat_pada, d.id""").fetchall()]


def buat_daftar(nama, maks):
    """Buat daftar baru dan kembalikan id-nya. Nama kosong, kembar, atau melebihi batas ditolak dengan pesan ramah."""
    nama = " ".join((nama or "").split())
    if not nama:
        raise DbError("Nama daftar tidak boleh kosong.")
    with koneksi() as c:
        if c.execute("SELECT count(*) FROM daftar_keyword").fetchone()[0] >= maks:
            raise DbError(f"Sudah ada {maks} daftar (batas). Hapus satu dulu.")
        try:
            return c.execute("INSERT INTO daftar_keyword (nama) VALUES (%s) RETURNING id", (nama[:60],)).fetchone()[0]
        except psycopg.errors.UniqueViolation:
            raise DbError(f"Sudah ada daftar bernama '{nama}'.")


def ubah_daftar(daftar_id, nama=None, catatan=None):
    """Ganti nama dan/atau catatan daftar (catatan boleh dikosongkan)."""
    with koneksi() as c:
        if nama is not None:
            nama = " ".join(nama.split())
            if not nama:
                raise DbError("Nama daftar tidak boleh kosong.")
            try:
                c.execute("UPDATE daftar_keyword SET nama = %s WHERE id = %s", (nama[:60], daftar_id))
            except psycopg.errors.UniqueViolation:
                raise DbError(f"Sudah ada daftar bernama '{nama}'.")
        if catatan is not None:
            c.execute("UPDATE daftar_keyword SET catatan = %s WHERE id = %s", (catatan.strip()[:2000] or None, daftar_id))


def hapus_daftar(daftar_id):
    with koneksi() as c:
        c.execute("DELETE FROM daftar_keyword WHERE id = %s", (daftar_id,))


def isi_daftar(daftar_id):
    """[(keyword, catatan)] isi satu daftar, urut ditambahkan."""
    with koneksi() as c:
        return c.execute("SELECT keyword, catatan FROM isi_daftar WHERE daftar_id = %s ORDER BY dibuat_pada, keyword",
                         (daftar_id,)).fetchall()


def daftar_pemilik(keyword):
    """Nama semua daftar yang memuat keyword ini."""
    with koneksi() as c:
        return [r[0] for r in c.execute(
            "SELECT d.nama FROM isi_daftar k JOIN daftar_keyword d ON d.id = k.daftar_id WHERE k.keyword = %s "
            "ORDER BY d.dibuat_pada", (keyword,)).fetchall()]


def simpan_keyword(daftar_id, keyword, maks):
    """Tambah keyword ke satu daftar. Daftar yang penuh ditolak dengan pesan ramah; yang sudah ada diabaikan."""
    with koneksi() as c:
        ada = c.execute("SELECT 1 FROM isi_daftar WHERE daftar_id = %s AND keyword = %s", (daftar_id, keyword)).fetchone()
        if not ada and c.execute("SELECT count(*) FROM isi_daftar WHERE daftar_id = %s", (daftar_id,)).fetchone()[0] >= maks:
            raise DbError(f"Daftar ini penuh ({maks} keyword). Hapus satu dulu atau pilih daftar lain.")
        c.execute("INSERT INTO isi_daftar (daftar_id, keyword) VALUES (%s, %s) ON CONFLICT DO NOTHING", (daftar_id, keyword))


def hapus_keyword(daftar_id, keywords):
    with koneksi() as c:
        c.execute("DELETE FROM isi_daftar WHERE daftar_id = %s AND keyword = ANY(%s)", (daftar_id, list(keywords)))


def catat_keyword(daftar_id, keyword, catatan):
    with koneksi() as c:
        c.execute("UPDATE isi_daftar SET catatan = %s WHERE daftar_id = %s AND keyword = %s",
                  ((catatan or "").strip()[:2000] or None, daftar_id, keyword))


def _upsert_ringkasan(c, keyword, r):
    c.execute(
        """INSERT INTO etsy_ringkasan (tanggal, keyword, total_listing, views_per_hari, favorit_tengah, harga_tengah, n_listing)
           VALUES (%s, %s, %s, %s, %s, %s, %s)
           ON CONFLICT (tanggal, keyword) DO UPDATE SET total_listing = EXCLUDED.total_listing,
             views_per_hari = EXCLUDED.views_per_hari, favorit_tengah = EXCLUDED.favorit_tengah,
             harga_tengah = EXCLUDED.harga_tengah, n_listing = EXCLUDED.n_listing""",
        (hari_ini(), keyword, r["total"], r["views_per_hari"], r["favorit_tengah"], r["harga_tengah"], r["n"]))


def simpan_ringkasan(keyword, r):
    """Simpan ringkasan hari ini (hasil hitung.ringkas_keyword). Menyimpan ulang di hari yang sama MENGGANTI."""
    with koneksi() as c:
        _upsert_ringkasan(c, keyword, r)


def simpan_banyak(daftar_id, ringkasan, maks):
    """
    Simpan banyak keyword ke satu daftar dalam SATU koneksi (jauh lebih cepat ke Neon). ringkasan = {keyword: hasil ringkas}.
    Yang sudah ada diabaikan; yang tidak muat karena daftar penuh dilewati. Mengembalikan (tersimpan, tidak_muat).
    """
    tersimpan, penuh = [], []
    with koneksi() as c:
        ada = {r[0] for r in c.execute("SELECT keyword FROM isi_daftar WHERE daftar_id = %s", (daftar_id,)).fetchall()}
        for kw, r in ringkasan.items():
            if kw not in ada and len(ada) >= maks:
                penuh.append(kw)
                continue
            c.execute("INSERT INTO isi_daftar (daftar_id, keyword) VALUES (%s, %s) ON CONFLICT DO NOTHING", (daftar_id, kw))
            ada.add(kw)
            _upsert_ringkasan(c, kw, r)
            tersimpan.append(kw)
    return tersimpan, penuh


def riwayat_ringkasan(keywords):
    """Semua ringkasan harian untuk keyword yang diminta: [(tanggal, keyword, total, views/hari, favorit, harga, n)]."""
    with koneksi() as c:
        return c.execute(
            "SELECT tanggal, keyword, total_listing, views_per_hari, favorit_tengah, harga_tengah, n_listing "
            "FROM etsy_ringkasan WHERE keyword = ANY(%s) ORDER BY tanggal", (list(keywords),)).fetchall()


def toko_semua():
    """[{shop_id, nama, peran}] toko yang dipantau; 'saya' paling atas."""
    with koneksi() as c:
        return [{"shop_id": i, "nama": n, "peran": p} for i, n, p in c.execute(
            "SELECT shop_id, nama, peran FROM toko_pantau ORDER BY (peran = 'saya') DESC, dibuat_pada").fetchall()]


def tambah_toko(toko, peran, maks_pesaing):
    """Pantau satu toko (dict dari etsy_client.cari_toko). 'saya' hanya satu: yang baru menggantikan yang lama."""
    with koneksi() as c:
        ada = c.execute("SELECT peran FROM toko_pantau WHERE shop_id = %s", (toko["shop_id"],)).fetchone()
        if ada:
            raise DbError(f"Toko '{toko['nama']}' sudah dipantau (sebagai {ada[0]}).")
        if peran == "saya":
            c.execute("DELETE FROM toko_pantau WHERE peran = 'saya'")
        elif c.execute("SELECT count(*) FROM toko_pantau WHERE peran = 'pesaing'").fetchone()[0] >= maks_pesaing:
            raise DbError(f"Sudah {maks_pesaing} pesaing (batas). Hapus satu dulu.")
        c.execute("INSERT INTO toko_pantau (shop_id, nama, peran) VALUES (%s, %s, %s)",
                  (toko["shop_id"], toko["nama"], peran))


def hapus_toko(shop_id):
    with koneksi() as c:
        c.execute("DELETE FROM toko_pantau WHERE shop_id = %s", (shop_id,))


def simpan_toko_harian(shop_id, r):
    """Catatan hari ini (dict: terjual, ulasan, favorit_toko, listing_aktif, views_total, favorit_listing_total).
    Menyimpan ulang di hari yang sama MENGGANTI; angka yang tidak dikirim tidak menimpa yang sudah ada."""
    with koneksi() as c:
        c.execute(
            """INSERT INTO toko_harian (tanggal, shop_id, terjual, ulasan, favorit_toko, listing_aktif, views_total, favorit_listing_total)
               VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
               ON CONFLICT (tanggal, shop_id) DO UPDATE SET terjual = EXCLUDED.terjual, ulasan = EXCLUDED.ulasan,
                 favorit_toko = EXCLUDED.favorit_toko, listing_aktif = EXCLUDED.listing_aktif,
                 views_total = coalesce(EXCLUDED.views_total, toko_harian.views_total),
                 favorit_listing_total = coalesce(EXCLUDED.favorit_listing_total, toko_harian.favorit_listing_total)""",
            (hari_ini(), shop_id, r.get("terjual"), r.get("ulasan"), r.get("favorit_toko"), r.get("listing_aktif"),
             r.get("views_total"), r.get("favorit_listing_total")))


def riwayat_toko():
    """Semua catatan harian toko yang masih dipantau: [(tanggal, shop_id, terjual, ulasan, favorit_toko, listing_aktif, views_total)]."""
    with koneksi() as c:
        return c.execute("SELECT tanggal, shop_id, terjual, ulasan, favorit_toko, listing_aktif, views_total "
                         "FROM toko_harian ORDER BY tanggal").fetchall()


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
