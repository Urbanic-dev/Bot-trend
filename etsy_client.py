"""Klien Etsy Open API v3 (baca listing publik saja, tanpa login akun).

Uji kunci:  python etsy_client.py
Kunci dibaca dari .env dan TIDAK pernah dicetak.
"""
import os
from concurrent.futures import ThreadPoolExecutor

import requests
from dotenv import load_dotenv

load_dotenv()
BASE = "https://openapi.etsy.com/v3/application"


class EtsyError(Exception):
    def __init__(self, pesan, kode=None):
        super().__init__(pesan)
        self.kode = kode


def rapikan(x):
    """Ambil hanya kolom yang kita pakai. Harga Etsy = amount / divisor (600/100 = $6,00)."""
    h = x.get("price") or {}
    harga = h["amount"] / h["divisor"] if h.get("amount") is not None and h.get("divisor") else None
    return {"listing_id": x["listing_id"], "judul": x.get("title"), "url": x.get("url"), "harga": harga,
            "mata_uang": h.get("currency_code"), "views": x.get("views"), "favorit": x.get("num_favorers"),
            "dibuat": x.get("original_creation_timestamp") or x.get("created_timestamp"),  # detik sejak 1970
            "tags": x.get("tags") or [], "shop_id": x.get("shop_id")}


def cari_keyword(keyword, jumlah):
    """(total listing aktif yang cocok di seluruh Etsy, `jumlah` listing teratas yang sudah dirapikan)."""
    j = cari_listing(keyword, limit=jumlah)
    return j.get("count"), [rapikan(x) for x in j.get("results", [])]


def listing_teratas(keyword, jumlah):
    """`jumlah` listing teratas (urutan relevansi Etsy) untuk satu keyword, sudah dirapikan."""
    return cari_keyword(keyword, jumlah)[1]


def _get(jalur, params):
    """GET ke API Etsy (hanya data publik). Mengembalikan JSON; selain 200 jadi EtsyError."""
    kunci, rahasia = os.getenv("ETSY_KEYSTRING"), os.getenv("ETSY_SHARED_SECRET")
    if not kunci or not rahasia:
        raise EtsyError("ETSY_KEYSTRING / ETSY_SHARED_SECRET belum diisi di .env")
    # Sejak 9 Feb 2026 Etsy meminta format keystring:secret.
    r = requests.get(BASE + jalur, headers={"x-api-key": f"{kunci}:{rahasia}"}, params=params, timeout=30)
    if r.status_code != 200:
        raise EtsyError(f"Etsy menjawab {r.status_code}: {r.text[:200]}", r.status_code)
    return r.json()


def cari_listing(keyword, limit=5):
    """Ambil listing aktif untuk satu keyword. Mengembalikan jawaban Etsy: {"count": ..., "results": [...]}."""
    return _get("/listings/active", {"keywords": keyword, "limit": limit, "sort_on": "score"})


def rapikan_toko(x):
    """Kolom toko yang kita pakai. terjual = total penjualan sepanjang masa (kumulatif)."""
    return {"shop_id": x["shop_id"], "nama": x.get("shop_name"), "terjual": x.get("transaction_sold_count"),
            "ulasan": x.get("review_count"), "favorit_toko": x.get("num_favorers"),
            "listing_aktif": x.get("listing_active_count")}


def cari_toko(nama):
    """Toko dengan nama persis ini (huruf besar/kecil diabaikan), atau None kalau tidak ada."""
    nama = (nama or "").strip()
    if not nama:
        return None
    for x in _get("/shops", {"shop_name": nama, "limit": 5}).get("results", []):
        if (x.get("shop_name") or "").lower() == nama.lower():
            return rapikan_toko(x)
    return None


def ambil_toko(shop_id):
    return rapikan_toko(_get(f"/shops/{shop_id}", {}))


def kategori_utama():
    """[(taxonomy_id, nama)] kategori utama resmi Etsy (Accessories, Art & Collectibles, ...)."""
    return [(n["id"], n["name"]) for n in _get("/seller-taxonomy/nodes", {}).get("results", [])]


def listing_terbaru(taxonomy_id, halaman=5):
    """
    (total listing aktif di kategori itu, listing yang PALING BARU DIAKTIFKAN, sudah dirapikan; 100 per halaman).
    Urutan Etsy "created" mengikuti waktu listing diaktifkan/diperpanjang, BUKAN waktu produk dibuat: sebagian besar
    adalah perpanjangan listing lama. Pakai hitung.filter_baru untuk memilih yang produknya benar-benar baru.
    """
    def ambil(n):
        return _get("/listings/active", {"taxonomy_id": taxonomy_id, "limit": 100, "offset": n * 100,
                                         "sort_on": "created", "sort_order": "desc"})

    with ThreadPoolExecutor(max_workers=halaman) as pool:           # paralel: 5 halaman ~2 detik, bukan ~9
        jawaban = list(pool.map(ambil, range(halaman)))
    hasil, terlihat = [], set()
    for j in jawaban:                                              # urutan berubah selagi diambil: buang listing kembar
        for x in j.get("results", []):
            if x["listing_id"] not in terlihat:
                terlihat.add(x["listing_id"])
                hasil.append(rapikan(x))
    return jawaban[0].get("count"), hasil


def listing_toko(shop_id, maks=500):
    """Semua listing aktif satu toko (maks `maks`, per 100 listing = 1 panggilan), sudah dirapikan."""
    hasil, offset = [], 0
    while offset < maks:
        j = _get(f"/shops/{shop_id}/listings/active", {"limit": min(100, maks - offset), "offset": offset})
        halaman = j.get("results", [])
        hasil += [rapikan(x) for x in halaman]
        offset += len(halaman)
        if not halaman or offset >= (j.get("count") or 0):
            break
    return hasil


if __name__ == "__main__":
    try:
        hasil = listing_teratas("vtuber avatar", 3)
    except (EtsyError, requests.RequestException) as e:
        print("GAGAL:", e)
        if getattr(e, "kode", None) in (401, 403):
            print("-> Kunci salah, atau status aplikasi masih pending. Cek 'Your Apps' di developer.etsy.com.")
        raise SystemExit(1)
    print(f"BERHASIL: {len(hasil)} listing diterima")
    for x in hasil:
        print("-", str(x["judul"])[:60], "| favorit:", x["favorit"], "| harga:", x["harga"], x["mata_uang"],
              "| views:", x["views"])
