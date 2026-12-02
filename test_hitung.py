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

# --- penjualan baru dari angka "terjual" (produk yang SAMA di dua hari)
from hitung import penjualan_harian, ringkasan_terjual

TREN["min_produk_cocok"] = 3
rs, rl = [], []


def snapv(sid, tgl, produk):  # produk = {judul: terjual}
    rs.append({"id": sid, "tanggal": tgl, "keyword": "k", "platform": "vgen"})
    for j, t in produk.items():
        rl.append({"snapshot_id": sid, "judul": j, "terjual": t})


snapv(1, hari, {"A": 100, "B": 200, "C": 300, "D": 50, "E": 500, "BARU": 7})
snapv(2, hari - pd.Timedelta(days=7), {"A": 90, "B": 190, "C": 280, "D": 50, "E": 600})  # E turun (salah baca) -> dibuang
snapv(3, hari - pd.Timedelta(days=30), {"A": 10, "B": 20})                                  # hanya 2 produk cocok -> data kurang
sv, lv = pd.DataFrame(rs), pd.DataFrame(rl)
t = ringkasan_terjual(sv, lv, TREN).iloc[0]
assert t["n_produk"] == 6 and t["total_terjual"] == 1157
assert t["baru_7"] == 10 + 10 + 20 + 0 and t["cocok_7"] == 4 and t["hari_7"] == 7   # A,B,C,D; E dibuang; BARU tidak ada di hari lama
assert t["baru_30"] is None and t["cocok_30"] == 2                                  # cocok < 3 -> tidak dihitung

h = penjualan_harian(sv, lv, "k", "vgen", TREN)
assert len(h) == 0   # jarak antar snapshot 23 dan 7 hari (> 3 hari): tidak ada titik harian

rs2, rl2 = [], []
rs, rl = rs2, rl2
snapv(1, hari - pd.Timedelta(days=2), {"A": 100, "B": 100, "C": 100})
snapv(2, hari, {"A": 110, "B": 110, "C": 120})
h = penjualan_harian(pd.DataFrame(rs2), pd.DataFrame(rl2), "k", "vgen", TREN)
assert len(h) == 1 and h["nilai"].iloc[0] == 40 / 2 and h["n"].iloc[0] == 3   # 40 penjualan baru / 2 hari
print("Perhitungan penjualan baru LOLOS.")

# --- angka permintaan manual: parsing, impor CSV, peringkat
from hitung import baca_csv_permintaan, ke_angka, peringkat_permintaan

assert ke_angka("1,234") == 1234 and ke_angka("1.5K") == 1500 and ke_angka("2M") == 2_000_000 and ke_angka(12) == 12
assert ke_angka("<10") is None and ke_angka("-") is None and ke_angka("N/A") is None and ke_angka(None) is None
assert ke_angka("-5") is None  # volume tidak boleh negatif

csv = pd.DataFrame({"Keyword": ["VTuber Model", "pngtuber", "vtuber model", "bad", "", "emotes"],
                    "Volume": ["1,200", "3.5K", "999", "N/A", "50", "<10"]})
baris, lewat = baca_csv_permintaan(csv, "Keyword", "Volume")
assert [(b["keyword"], b["nilai"]) for b in baris] == [("vtuber model", 1200), ("pngtuber", 3500)]
assert lewat == 4   # kembar, angka tak terbaca, keyword kosong, "<10"

man = pd.DataFrame([
    {"keyword": "a", "platform": "etsy", "nilai": 100, "satuan": "u", "sumber": "Alura", "tanggal": pd.Timestamp("2026-11-01")},
    {"keyword": "a", "platform": "etsy", "nilai": 150, "satuan": "u", "sumber": "Alura", "tanggal": pd.Timestamp("2026-11-20")},
    {"keyword": "b", "platform": "etsy", "nilai": 400, "satuan": "u", "sumber": "Alura", "tanggal": pd.Timestamp("2026-11-20")},
    {"keyword": "c", "platform": "etsy", "nilai": 9999, "satuan": "u", "sumber": "eRank", "tanggal": pd.Timestamp("2026-11-20")},  # sumber lain: tidak dicampur
])
pr = peringkat_permintaan(man, "Alura", "etsy", "u")
assert list(pr["keyword"]) == ["b", "a"] and pr["nilai"].tolist() == [400, 150]
assert pr.loc[1, "sebelumnya"] == 100 and round(pr.loc[1, "persen"]) == 50 and pd.isna(pr.loc[0, "persen"])
print("Peringkat permintaan LOLOS.")

# --- minat Etsy: selisih views/favorit untuk LISTING YANG SAMA
from hitung import ringkasan_etsy
from etsy_client import rapikan

assert rapikan({"listing_id": 1, "price": {"amount": 11250, "divisor": 100, "currency_code": "USD"},
                "views": 5, "num_favorers": 2})["harga"] == 112.5   # harga = amount / divisor

T = {"min_produk_cocok": 3, "toleransi_hari_7": 1, "toleransi_hari_30": 3}
d0, d7 = pd.Timestamp("2026-11-21"), pd.Timestamp("2026-11-28")
def e(tgl, kw, lid, v, f):
    return {"tanggal": tgl, "keyword": kw, "listing_id": lid, "views": v, "favorit": f}
rows = [e(d0, "k", i, 100, 10) for i in (1, 2, 3, 4)] + [e(d7, "k", i, 100 + 10 * i, 10 + i) for i in (1, 2, 3, 4)]
rows += [e(d7, "k", 99, 5000, 500)]                      # listing baru: tidak ada pembandingnya -> tidak dihitung
rows += [e(d0, "sedikit", 1, 1, 1), e(d7, "sedikit", 1, 9, 2)]   # hanya 1 listing cocok -> data kurang
r = ringkasan_etsy(pd.DataFrame(rows), T).set_index("keyword")
assert r.loc["k", "views_7"] == 100 and r.loc["k", "favorit_7"] == 10 and r.loc["k", "cocok_7"] == 4 and r.loc["k", "hari_7"] == 7
assert r.loc["k", "n_listing"] == 5 and r.loc["k", "views_total"] == 100 * 4 + 100 + 5000
assert pd.isna(r.loc["k", "views_30"])                   # tidak ada data ~30 hari lalu
assert pd.isna(r.loc["sedikit", "views_7"]) and r.loc["sedikit", "cocok_7"] == 1
rows2 = [e(d0, "k", i, 100, 10) for i in (1, 2, 3)] + [e(d7, "k", 1, 90, 10)] + [e(d7, "k", i, 150, 12) for i in (2, 3)]
r2 = ringkasan_etsy(pd.DataFrame(rows2), T).set_index("keyword")
assert pd.isna(r2.loc["k", "views_7"]) and r2.loc["k", "cocok_7"] == 2   # views turun = salah baca, dibuang
print("Minat Etsy LOLOS.")

# --- cek keyword: views per hari & label populer
from hitung import label_populer, views_per_hari

DAY = 86400
now = 1_800_000_000
tua = [{"views": 1000, "dibuat": now - 100 * DAY} for _ in range(5)]        # 10 views/hari
assert round(views_per_hari(tua, now), 6) == 10
assert views_per_hari(tua[:4], now) is None                                  # kurang dari 5 listing -> data kurang
baru = [{"views": 50, "dibuat": now - 5 * DAY} for _ in range(5)]            # terlalu baru -> dibuang
assert views_per_hari(baru, now) is None
assert views_per_hari([{"views": None, "dibuat": now - 100 * DAY}] * 5, now) is None
assert label_populer(10, [1, 2, 3])[0] == "populer"                          # di atas 3 dari 3
assert label_populer(2.5, [1, 2, 3])[0] == "populer"                         # di atas 2 dari 3 = tepat 2/3 -> populer
assert label_populer(1.5, [1, 2, 3])[0] == "sedang" and label_populer(0.5, [1, 2, 3])[0] == "kurang populer"
assert label_populer(5, [1, 2])[0] == "data kurang" and label_populer(None, [1, 2, 3])[0] == "data kurang"
print("Cek keyword LOLOS.")

# --- ringkasan keyword & tag terkait
from hitung import ringkas_keyword, tag_terkait

dl = [{"views": 1000, "dibuat": now - 100 * DAY, "favorit": f, "harga": h, "mata_uang": mu, "tags": tg}
      for f, h, mu, tg in [(10, 5.0, "USD", ["Vtuber", "pngtuber", "Anime"]), (20, 15.0, "USD", ["vtuber", "anime "]),
                           (30, 99.0, "EUR", ["vtuber"]), (40, None, "USD", []), (50, 10.0, "USD", None)]]
rk = ringkas_keyword(12345, dl, now)
assert rk["total"] == 12345 and rk["n"] == 5 and rk["favorit_tengah"] == 30 and rk["harga_tengah"] == 10   # EUR & harga kosong tidak dihitung
assert round(rk["views_per_hari"], 6) == 10
assert tag_terkait(dl, "PNGTuber") == [("vtuber", 3), ("anime", 2)]   # huruf besar/spasi disamakan, tag = keyword dibuang
assert ringkas_keyword(None, [], now) == {"total": None, "views_per_hari": None, "n": 0, "favorit_tengah": None, "harga_tengah": None}
print("Ringkasan keyword LOLOS.")

# --- listing baru (produk dibuat <= 7 hari), bukan sekadar baru diperpanjang
from hitung import filter_baru

ls = [{"id": 1, "dibuat": now - 1 * DAY}, {"id": 2, "dibuat": now - 7 * DAY}, {"id": 3, "dibuat": now - 7 * DAY - 60},
      {"id": 4, "dibuat": now - 400 * DAY}, {"id": 5, "dibuat": None}, {"id": 6}, {"id": 7, "dibuat": now + 10 * DAY}]
assert [x["id"] for x in filter_baru(ls, now, 7)] == [1, 2]        # tepat 7 hari masuk; lebih tua, kosong, dan "dari masa depan" tidak
assert filter_baru([], now) == [] and [x["id"] for x in filter_baru(ls, now, 500)] == [1, 2, 3, 4]
spam = [{"listing_id": i, "shop_id": 1, "tags": ["anime art card", "x"]} for i in range(5)] \
     + [{"listing_id": 10, "shop_id": 2, "tags": ["Anime Art Card"]}, {"listing_id": 11, "shop_id": 3, "tags": ["lain"]},
        {"listing_id": 12, "tags": ["lain"]}, {"listing_id": 13, "tags": ["lain"]}]         # dua listing tanpa shop_id: dihitung terpisah
assert tag_terkait(spam, "", per_toko=False) == [("anime art card", 6), ("x", 5), ("lain", 3)]   # per listing: satu penjual mendominasi
assert tag_terkait(spam, "", per_toko=True) == [("lain", 3), ("anime art card", 2), ("x", 1)]  # per toko: 5 listing satu toko = 1
print("Listing baru LOLOS.")

# --- pecah banyak keyword
from hitung import parse_keywords

assert parse_keywords("3d, Illustration ,PNGTuber") == (["3d", "illustration", "pngtuber"], 0)
assert parse_keywords("a;b\nc,,  ,d") == (["a", "b", "c", "d"], 0)                       # pemisah campur, kosong dibuang
assert parse_keywords("Vtuber   Model, vtuber model, VTUBER MODEL") == (["vtuber model"], 0)   # kembar & spasi ganda digabung
assert parse_keywords("x" * 200)[0] == ["x" * 80]                                         # dipotong 80 karakter
assert parse_keywords(",".join(f"k{i}" for i in range(13)), 10) == ([f"k{i}" for i in range(10)], 3)   # melebihi batas
assert parse_keywords("") == ([], 0) and parse_keywords(None) == ([], 0) and parse_keywords(" , ;") == ([], 0)
assert parse_keywords("pngtuber") == (["pngtuber"], 0)                                    # satu keyword tetap satu
print("Banyak keyword LOLOS.")

# --- nama toko dari nama atau link
from hitung import nama_toko_dari_isian

for isian in ("HeartOfUA", "  HeartOfUA  ", "https://www.etsy.com/shop/HeartOfUA", "http://etsy.com/shop/HeartOfUA/",
              "etsy.com/shop/HeartOfUA?ref=shop_profile#about", "https://www.etsy.com/id/shop/HeartOfUA",
              "https://www.etsy.com/uk/shop/HeartOfUA/items", "HTTPS://WWW.ETSY.COM/SHOP/HeartOfUA", "https://www.etsy.com/en-gb/shop/HeartOfUA"):
    assert nama_toko_dari_isian(isian) == ("HeartOfUA", None), isian
assert nama_toko_dari_isian("https://www.etsy.com/shop/Toko_Ku-2")[0] == "Toko_Ku-2"            # garis bawah & strip valid
assert nama_toko_dari_isian("")[0] is None and nama_toko_dari_isian(None)[0] is None and nama_toko_dari_isian("   ")[0] is None
for bukan_toko in ("https://www.etsy.com/listing/123456/judul", "https://www.etsy.com/", "https://contoh.com/shop/abc", "etsy.com/market/pngtuber"):
    nama, galat = nama_toko_dari_isian(bukan_toko)
    assert nama is None and "bukan link toko" in galat, bukan_toko
print("Nama toko dari link LOLOS.")

# --- toko: selisih harian, peringkat, tren views, health check
from hitung import cek_kesehatan, peringkat_penjualan, selisih_harian, tren_views

D = pd.Timestamp("2026-12-01")
def t(n):
    return D + pd.Timedelta(days=n)
rows = [{"tanggal": t(0), "shop_id": 1, "terjual": 100}, {"tanggal": t(1), "shop_id": 1, "terjual": 110},
        {"tanggal": t(2), "shop_id": 1, "terjual": 110}, {"tanggal": t(5), "shop_id": 1, "terjual": 130},      # jarak 3 hari: dibagi rata
        {"tanggal": t(11), "shop_id": 1, "terjual": 200},                                                      # jarak 6 hari: dilewati
        {"tanggal": t(0), "shop_id": 2, "terjual": 50}, {"tanggal": t(1), "shop_id": 2, "terjual": 40},        # turun: dibuang
        {"tanggal": t(1), "shop_id": 3, "terjual": 5}, {"tanggal": t(2), "shop_id": 3, "terjual": 305}]
sel = selisih_harian(pd.DataFrame(rows), "terjual")
s1 = sel[sel["shop_id"] == 1].sort_values("tanggal")
assert [round(v, 3) for v in s1["nilai"]] == [10.0, 0.0, round(20 / 3, 3)] and 2 not in set(sel["shop_id"])
pr = peringkat_penjualan(pd.DataFrame(rows), {1: "A", 2: "B", 3: "C"})
assert list(pr["nama"]) == ["C", "A"] and pr.loc[0, "nilai"] == 300 and round(pr.loc[1, "nilai"], 3) == round(20 / 3, 3)
assert peringkat_penjualan(pd.DataFrame(columns=["tanggal", "shop_id", "terjual"]), {}).empty

# views: 56 hari, +5/hari di 28 hari pertama dan +10/hari di 28 hari terakhir -> naik 100%
views, total = [], 0
for n in range(57):
    total += 5 if n <= 28 else 10
    views.append({"tanggal": t(n), "shop_id": 1, "views_total": total})
tv = tren_views(pd.DataFrame(views), 1)
assert tv["total_sekarang"] == 280 and tv["total_sebelum"] == 140 and round(tv["persen"]) == 100
assert tv["n_sekarang"] == 28 and tv["n_sebelum"] == 28
tv2 = tren_views(pd.DataFrame(views[-20:]), 1)                     # hanya 19 hari: jendela sebelumnya kosong -> data kurang
assert tv2["persen"] is None and tv2["total_sebelum"] is None and tv2["n_sekarang"] == 19
assert tren_views(pd.DataFrame(views), 99)["persen"] is None       # toko tanpa data

bagus = {"judul": "x" * 50, "url": "u1", "views": 10, "tags": [f"tag {i}" for i in range(13)]}
buruk = {"judul": "pendek", "url": "u2", "views": 5, "tags": ["satu", "dua kata"]}
sedang = {"judul": "y" * 45, "url": "u3", "views": 999, "tags": [f"tag {i}" for i in range(12)] + ["kata"]}   # 13 tag, 1 satu kata
kh = cek_kesehatan([bagus, buruk, sedang, {"judul": None, "url": "u4", "views": None, "tags": None}], 13, 40)
assert (kh["tag_kurang"], kh["tag_satu_kata"], kh["judul_pendek"], kh["listing_bermasalah"]) == (2, 2, 2, 3)
assert [p["url"] for p in kh["perbaikan"]] == ["u2", "u4", "u3"]   # masalah terbanyak dulu, lalu views terbesar
assert kh["perbaikan"][0]["masalah"] == ["tag kurang (2 dari 13)", "1 tag satu kata", "judul pendek"]
assert cek_kesehatan([bagus])["listing_bermasalah"] == 0 and cek_kesehatan([])["n_listing"] == 0
print("Toko LOLOS.")
