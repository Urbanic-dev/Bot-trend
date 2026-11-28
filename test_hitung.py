"""Cek otomatis untuk perhitungan tren. Jalankan: python test_hitung.py (tanpa database, tanpa kredit)."""
import pandas as pd

from hitung import label_perubahan, ringkasan

TREN = {"tajam_persen": 20, "stabil_persen": 5, "min_listing_berharga": 5, "toleransi_hari_7": 1, "toleransi_hari_30": 3}

# --- label: batas tepat 20% BUKAN "tajam" (aturannya "lebih dari 20%")
assert label_perubahan(20.01, TREN)[0] == "naik tajam"
assert label_perubahan(20, TREN)[0] == "naik sedikit"
assert label_perubahan(5, TREN)[0] == "stabil" and label_perubahan(-5, TREN)[0] == "stabil"
assert label_perubahan(-5.1, TREN)[0] == "turun sedikit"
assert label_perubahan(-20, TREN)[0] == "turun sedikit" and label_perubahan(-20.1, TREN)[0] == "turun"
assert label_perubahan(None, TREN)[0] == "data kurang"

# --- data buatan: 3 snapshot (hari ini, 7 hari lalu, 30 hari lalu) untuk satu keyword+platform
hari = pd.Timestamp("2026-11-28")
snap_rows, lst_rows = [], []


def tambah(sid, tgl, harga_list, total=None, url=None, mata_uang="USD", jenis="tetap", sumber="https://x/a"):
    snap_rows.append({"id": sid, "tanggal": tgl, "keyword": "k", "platform": "p", "total_layanan": total,
                      "total_layanan_url": url})
    for i, h in enumerate(harga_list):
        lst_rows.append({"snapshot_id": sid, "judul": f"j{sid}-{i}", "harga": h, "mata_uang": mata_uang,
                         "jenis_harga": jenis, "sumber_url": sumber})


tambah(1, hari, [30, 30, 30, 30, 30], total=1200, url="https://x/kategori")                    # median 30
tambah(2, hari - pd.Timedelta(days=7), [20, 20, 20, 20, 20], total=1000, url="https://x/kategori")  # median 20 -> +50%
tambah(3, hari - pd.Timedelta(days=30), [60, 60, 60, 60, 60], total=1000, url="https://x/LAIN")     # beda link
tambah(4, hari - pd.Timedelta(days=1), [999, 999, 999, 999, 999], mata_uang="EUR")                  # bukan USD: diabaikan
tambah(5, hari - pd.Timedelta(days=2), [5, 5, 5, 5, 5], jenis="per_jam")                            # per jam: diabaikan
tambah(6, hari - pd.Timedelta(days=3), [5, 5, 5, 5, 5], sumber="https://upwork.com/freelance-jobs/apply/x")  # lowongan: diabaikan
snap = pd.DataFrame(snap_rows)
lst = pd.DataFrame(lst_rows)

r = ringkasan(snap, lst, TREN).iloc[0]
assert r["median_hari_ini"] == 30 and r["sekarang"] == 30 and r["dulu_7"] == 20 and round(r["persen_7"]) == 50 and r["label_7"] == "naik tajam"
assert r["dulu_30"] == 60 and round(r["persen_30"]) == -50 and r["label_30"] == "turun"
# pesaing: 30 hari lalu memakai link BERBEDA -> tidak boleh dibandingkan
assert r["pesaing"] == 1200 and r["pesaing_label_7"] == "naik sedikit" and r["pesaing_dulu_7"] == 1000  # +20% (tepat 20, bukan tajam)
assert r["pesaing_label_30"] == "data kurang" and r["pesaing_dulu_30"] is None

# --- sampel kurang (< 5 listing berharga) -> "data kurang", bukan angka tebakan
snap2 = snap[snap["id"].isin([1, 2])].copy()
lst2 = lst[~((lst["snapshot_id"] == 2) & (lst["judul"] != "j2-0"))]  # snapshot 7 hari lalu hanya sisa 1 listing
r2 = ringkasan(snap2, lst2, TREN).iloc[0]
assert r2["label_7"] == "data kurang" and r2["persen_7"] is None

print("Semua perhitungan LOLOS.")
