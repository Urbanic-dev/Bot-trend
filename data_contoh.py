"""
DATA CONTOH (SIMULASI, BUKAN DATA NYATA) untuk melihat tampilan dashboard sebelum ada riwayat 30 hari.
Tidak menyentuh database. Link-nya sengaja mengarah ke contoh.invalid supaya tidak tertukar dengan sumber asli.
"""
import random
from datetime import datetime, timedelta, timezone

import pandas as pd

# Kecenderungan harga selama periode: dipakai bergilir supaya semua label (naik tajam ... turun) terlihat.
ARAH = [0.40, 0.12, 0.0, -0.10, -0.35, 0.03, 0.25, -0.02]
HARGA_DASAR = {"etsy": 25, "vgen": 60, "fiverr": 35, "upwork": 45}


def _terjual(produk, rnd, kw, pl, j, hari_ke, arah):
    """Hanya VGen yang menampilkan 'terjual', berupa angka KUMULATIF yang naik dari hari ke hari (seperti aslinya)."""
    if pl != "vgen":
        return None
    awal, laju = produk.setdefault((kw, pl, j), (rnd.randint(20, 600), rnd.uniform(0.1, 1.5) * (1 + arah)))
    return round(awal + max(laju, 0) * hari_ke)


def buat_contoh(keywords, platforms, jumlah_hari=45):
    rnd = random.Random(7)
    hari_ini = pd.Timestamp(datetime.now(timezone(timedelta(hours=7))).date())
    snap, lst, sid = [], [], 0
    produk = {}  # (keyword, platform, nomor produk) -> (terjual awal, laju terjual per hari), tetap sepanjang waktu
    for i, (kw, pl) in enumerate((k, p) for k in keywords for p in platforms):
        arah = ARAH[i % len(ARAH)]
        for d in range(jumlah_hari, -1, -1):  # d = berapa hari yang lalu
            if d and rnd.random() < 0.08:
                continue  # sesekali ada hari yang terlewat, seperti kenyataan
            tgl = hari_ini - pd.Timedelta(days=d)
            median = HARGA_DASAR[pl] * (1 + arah * (jumlah_hari - d) / jumlah_hari) * rnd.uniform(0.96, 1.04)
            n = 3 if rnd.random() < 0.06 else rnd.randint(8, 16)  # sesekali sampel kecil -> "data kurang"
            sid += 1
            total = None
            if pl == "fiverr":
                total = round(6000 * (1 + arah * 0.5 * (jumlah_hari - d) / jumlah_hari) * rnd.uniform(0.99, 1.01))
            snap.append({"id": sid, "tanggal": tgl, "diambil_pada": tgl, "keyword": kw, "platform": pl,
                         "total_layanan": total,
                         "total_layanan_url": "https://contoh.invalid/fiverr/kategori" if total else None,
                         "total_layanan_label": "data nyata" if total else "perkiraan", "ringkasan": None})
            for j in range(n):
                lst.append({"snapshot_id": sid, "judul": f"[CONTOH] {kw} #{j + 1}",
                            "harga": round(median * rnd.lognormvariate(0, 0.3), 2), "harga_asli": None,
                            "mata_uang": "USD", "jenis_harga": "tetap" if pl == "etsy" else "mulai_dari",
                            "diskon_persen": None, "terjual": _terjual(produk, rnd, kw, pl, j, jumlah_hari - d, arah),
                            "rating": None, "jumlah_ulasan": None, "tanggal_listing": None,
                            "sumber_url": f"https://contoh.invalid/{pl}/{j + 1}", "kutipan": "data simulasi",
                            "label": "data nyata"})
    return pd.DataFrame(snap), pd.DataFrame(lst)
