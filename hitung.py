"""
Perhitungan tren. SEMUA dikerjakan kode biasa (pandas), bukan AI.

Aturan (angka-angkanya ada di settings.json -> "tren"):
  - Persen perubahan = (hari ini - dulu) / dulu x 100.
  - > +20%  "naik tajam" | +5..+20% "naik sedikit" | -5..+5% "stabil" | -20..-5% "turun sedikit" | < -20% "turun".
  - Yang dibandingkan hanya MEDIAN HARGA (USD) dan jumlah pesaing dari LINK SUMBER YANG SAMA.
    Jumlah listing yang diekstrak TIDAK dipakai: itu bisa berubah hanya karena Gemini menulis lebih sedikit/banyak.
  - Sampel harus cukup (min_listing_berharga) di kedua hari, kalau tidak hasilnya "data kurang" (tidak ditebak).
"""
import re

import pandas as pd


def parse_keywords(teks, maks=10):
    """
    Pecah isian kotak cari jadi daftar keyword: dipisah koma, titik koma, atau baris baru. Huruf kecil, spasi dirapikan,
    keyword kembar digabung (urutan pertama dipertahankan), tiap keyword maksimal 80 karakter.
    Mengembalikan (daftar maksimal `maks` keyword, jumlah keyword yang dibuang karena melebihi batas).
    """
    hasil, terlihat = [], set()
    for bagian in re.split(r"[,;\n]+", teks or ""):
        k = " ".join(bagian.lower().split())[:80]
        if k and k not in terlihat:
            terlihat.add(k)
            hasil.append(k)
    return hasil[:maks], max(0, len(hasil) - maks)


def nama_toko_dari_isian(teks):
    """
    Terima nama toko ATAU link toko Etsy (mis. https://www.etsy.com/shop/NAMA?ref=x, etsy.com/id/shop/NAMA).
    Mengembalikan (nama, None) atau (None, pesan galat).
    """
    t = (teks or "").strip()
    if not t:
        return None, "Ketik nama toko atau tempel link toko dulu."
    if re.search(r"etsy\.com|^https?://", t, re.I):
        m = re.search(r"etsy\.com/(?:[a-z]{2}(?:-[a-z]{2})?/)?shop/([A-Za-z0-9_-]+)", t, re.I)
        if m:
            return m.group(1), None
        return None, "Itu bukan link toko. Pakai link seperti etsy.com/shop/NAMA (link listing belum didukung)."
    return t, None


def label_perubahan(persen, tren):
    """Ubah persen jadi (label, ikon). Ikon dipasang supaya makna tidak hanya bergantung pada warna."""
    if persen is None or pd.isna(persen):
        return "data kurang", "–"
    tajam, stabil = tren["tajam_persen"], tren["stabil_persen"]
    if persen > tajam:
        return "naik tajam", "▲▲"
    if persen > stabil:
        return "naik sedikit", "▲"
    if persen >= -stabil:
        return "stabil", "●"
    if persen >= -tajam:
        return "turun sedikit", "▼"
    return "turun", "▼▼"


def seri_median(snap, lst):
    """
    Median harga (USD) per snapshot. Tabel hasil: keyword, platform, tanggal, nilai, n.
    Yang dikeluarkan: mata uang selain USD, harga per jam, lowongan klien Upwork (anggaran klien bukan
    harga jasa), dan judul kembar dalam satu snapshot.
    """
    l = lst.merge(snap[["id", "tanggal", "keyword", "platform"]], left_on="snapshot_id", right_on="id")
    l = l[(l["mata_uang"] == "USD") & l["harga"].notna() & (l["jenis_harga"] != "per_jam")]
    l = l[~l["sumber_url"].fillna("").str.contains("/freelance-jobs/")]
    l = l.drop_duplicates(["snapshot_id", "judul"])
    if l.empty:
        return pd.DataFrame(columns=["keyword", "platform", "tanggal", "nilai", "n"])
    g = l.groupby(["keyword", "platform", "tanggal"])["harga"].agg(nilai="median", n="count").reset_index()
    return g


def nilai_pada(seri, tanggal_target, toleransi_hari, min_n):
    """Nilai dari hari yang paling dekat dengan tanggal_target (selisih maksimal toleransi_hari) dan sampelnya cukup."""
    if seri.empty:
        return None
    s = seri[seri["n"] >= min_n].copy()
    s["selisih"] = (s["tanggal"] - tanggal_target).abs().dt.days
    s = s[s["selisih"] <= toleransi_hari].sort_values(["selisih", "tanggal"])
    return float(s["nilai"].iloc[0]) if len(s) else None


def persen(sekarang, dulu):
    if sekarang is None or dulu is None or dulu == 0:
        return None
    return (sekarang - dulu) / dulu * 100


def _bandingkan(seri, hari, sekarang, tren, min_n):
    """Bandingkan nilai 'sekarang' dengan 7 dan 30 hari sebelum `hari`. Mengembalikan dict."""
    out = {}
    for h in (7, 30):
        dulu = nilai_pada(seri, hari - pd.Timedelta(days=h), tren[f"toleransi_hari_{h}"], min_n)
        p = persen(sekarang, dulu)
        label, ikon = label_perubahan(p, tren)
        out[f"dulu_{h}"], out[f"persen_{h}"], out[f"label_{h}"], out[f"ikon_{h}"] = dulu, p, label, ikon
    return out


def ringkasan(snap, lst, tren):
    """
    Satu baris per keyword x platform: harga & pesaing hari ini vs 7 dan 30 hari lalu.
    "Hari ini" = tanggal snapshot terbaru untuk keyword+platform itu.
    """
    min_n = tren["min_listing_berharga"]
    med = seri_median(snap, lst)
    baris = []
    for (kw, pl), s in snap.groupby(["keyword", "platform"]):
        terbaru = s.loc[s["tanggal"].idxmax()]
        hari = terbaru["tanggal"]
        m = med[(med["keyword"] == kw) & (med["platform"] == pl)]
        sekarang_row = m[m["tanggal"] == hari]
        n = int(sekarang_row["n"].iloc[0]) if len(sekarang_row) else 0
        sekarang = float(sekarang_row["nilai"].iloc[0]) if n >= min_n else None
        baris_ini = {"keyword": kw, "platform": pl, "tanggal": hari, "hari_data": s["tanggal"].nunique(),
                     "n": n, "sekarang": sekarang,
                     # median hari ini selalu ditampilkan (kalau ada), tapi hanya dipakai membandingkan bila sampel cukup
                     "median_hari_ini": float(sekarang_row["nilai"].iloc[0]) if n else None,
                     **_bandingkan(m, hari, sekarang, tren, min_n)}

        # Pesaing (total layanan): hanya dibandingkan dengan hari yang memakai LINK SUMBER YANG SAMA.
        url = terbaru["total_layanan_url"]
        p = {"pesaing": None, "pesaing_url": None}
        if isinstance(url, str) and pd.notna(terbaru["total_layanan"]):
            sama = s[(s["total_layanan_url"] == url) & s["total_layanan"].notna()]
            seri_p = pd.DataFrame({"tanggal": sama["tanggal"], "nilai": sama["total_layanan"], "n": 1})
            p = {"pesaing": float(terbaru["total_layanan"]), "pesaing_url": url}
            for k, v in _bandingkan(seri_p, hari, p["pesaing"], tren, 1).items():
                p["pesaing_" + k] = v
        baris.append({**baris_ini, **p})
    return pd.DataFrame(baris)


# ---------------------------------------------------------------------------
# Petunjuk permintaan dari angka "terjual" (saat ini hanya VGen yang menampilkannya)
# ---------------------------------------------------------------------------
# "terjual" = jumlah terjual SEPANJANG MASA per produk. Total/median-nya berubah hanya karena produk yang muncul
# berbeda, jadi BUKAN tren. Yang dihitung sebagai tren: selisih terjual untuk PRODUK YANG SAMA di dua hari
# ("penjualan baru"). Produk dikenali dari judul. Selisih negatif dianggap salah baca dan dibuang.
def produk_terjual(snap, lst):
    """Listing yang punya angka terjual, lengkap dengan tanggal/keyword/platform; judul kembar dibuang."""
    l = lst.merge(snap[["id", "tanggal", "keyword", "platform"]], left_on="snapshot_id", right_on="id")
    return l[l["terjual"].notna()].drop_duplicates(["snapshot_id", "judul"])


def _penjualan_baru(lama, baru, min_cocok):
    """(jumlah penjualan baru, jumlah produk cocok), atau (None, jumlah cocok) kalau produk cocoknya kurang."""
    m = lama.merge(baru, on="judul", suffixes=("_lama", "_baru"))
    m = m[m["terjual_baru"] - m["terjual_lama"] >= 0]
    if len(m) < min_cocok:
        return None, len(m)
    return float((m["terjual_baru"] - m["terjual_lama"]).sum()), len(m)


def ringkasan_terjual(snap, lst, tren):
    """Satu baris per keyword x platform yang punya angka terjual: kondisi hari ini + penjualan baru 7/30 hari."""
    p = produk_terjual(snap, lst)
    min_cocok = tren["min_produk_cocok"]
    baris = []
    for (kw, pl), g in p.groupby(["keyword", "platform"]):
        terbaru = g["tanggal"].max()
        skrg = g[g["tanggal"] == terbaru]
        r = {"keyword": kw, "platform": pl, "tanggal": terbaru, "n_produk": len(skrg),
             "total_terjual": float(skrg["terjual"].sum()), "median_terjual": float(skrg["terjual"].median())}
        for h in (7, 30):
            target = terbaru - pd.Timedelta(days=h)
            ada = [t for t in sorted(g["tanggal"].unique()) if t < terbaru
                   and abs((pd.Timestamp(t) - target).days) <= tren[f"toleransi_hari_{h}"]]
            if not ada:
                r[f"baru_{h}"], r[f"cocok_{h}"], r[f"hari_{h}"] = None, 0, None
                continue
            t0 = min(ada, key=lambda t: abs((pd.Timestamp(t) - target).days))
            r[f"baru_{h}"], r[f"cocok_{h}"] = _penjualan_baru(g[g["tanggal"] == t0], skrg, min_cocok)
            r[f"hari_{h}"] = (terbaru - pd.Timestamp(t0)).days
        baris.append(r)
    return pd.DataFrame(baris)


def penjualan_harian(snap, lst, keyword, platform, tren):
    """Penjualan baru PER HARI dari produk yang sama pada dua snapshot berurutan (jarak maksimal 3 hari)."""
    p = produk_terjual(snap, lst)
    g = p[(p["keyword"] == keyword) & (p["platform"] == platform)]
    tanggal = sorted(g["tanggal"].unique())
    keluar = []
    for a, b in zip(tanggal[:-1], tanggal[1:]):
        jarak = (pd.Timestamp(b) - pd.Timestamp(a)).days
        if jarak > 3:
            continue
        jumlah, n = _penjualan_baru(g[g["tanggal"] == a], g[g["tanggal"] == b], tren["min_produk_cocok"])
        if jumlah is not None:
            keluar.append({"tanggal": pd.Timestamp(b), "nilai": jumlah / jarak, "n": n})
    return pd.DataFrame(keluar, columns=["tanggal", "nilai", "n"])


# ---------------------------------------------------------------------------
# Minat pembeli dari API resmi Etsy: views & favorit listing teratas per keyword
# ---------------------------------------------------------------------------
# views & favorit bersifat KUMULATIF sejak listing dibuat. Yang dihitung: selisihnya untuk LISTING YANG SAMA (dikenali
# dari listing_id) antara hari terbaru dan sekitar 7/30 hari lalu. Views tidak pernah turun, jadi selisih negatif dibuang
# (salah baca). Favorit boleh turun (orang membatalkan favorit), jadi selisihnya dibiarkan apa adanya.
def ringkasan_etsy(df, tren):
    """Satu baris per keyword: kondisi hari ini + views/favorit baru 7 dan 30 hari (None = data kurang)."""
    df = df.dropna(subset=["views", "favorit"])
    min_cocok = tren["min_produk_cocok"]
    baris = []
    for kw, g in df.groupby("keyword"):
        terbaru = g["tanggal"].max()
        skrg = g[g["tanggal"] == terbaru]
        r = {"keyword": kw, "tanggal": terbaru, "n_listing": len(skrg),
             "views_total": float(skrg["views"].sum()), "favorit_total": float(skrg["favorit"].sum())}
        for h in (7, 30):
            target = terbaru - pd.Timedelta(days=h)
            ada = [t for t in sorted(g["tanggal"].unique()) if t < terbaru
                   and abs((pd.Timestamp(t) - target).days) <= tren[f"toleransi_hari_{h}"]]
            r[f"views_{h}"] = r[f"favorit_{h}"] = r[f"hari_{h}"] = None
            r[f"cocok_{h}"] = 0
            if not ada:
                continue
            t0 = min(ada, key=lambda t: abs((pd.Timestamp(t) - target).days))
            m = g[g["tanggal"] == t0].merge(skrg, on="listing_id", suffixes=("_lama", "_baru"))
            m = m[m["views_baru"] >= m["views_lama"]]
            r[f"cocok_{h}"] = len(m)
            if len(m) >= min_cocok:
                r[f"views_{h}"] = float((m["views_baru"] - m["views_lama"]).sum())
                r[f"favorit_{h}"] = float((m["favorit_baru"] - m["favorit_lama"]).sum())
                r[f"hari_{h}"] = (terbaru - pd.Timestamp(t0)).days
        baris.append(r)
    return pd.DataFrame(baris)


# ---------------------------------------------------------------------------
# Toko yang dipantau: penjualan, views, dan Health Check (semua dari angka PUBLIK API Etsy)
# ---------------------------------------------------------------------------
# terjual & views_total bersifat KUMULATIF, jadi yang berguna adalah selisih antar hari yang dicatat. Jarak antar catatan
# maksimal 3 hari (lebih jauh = ada hari yang terlewat, selisihnya tidak adil dibagi rata), dibagi jumlah harinya.
# Selisih negatif dibuang: angka kumulatif tidak mungkin turun, berarti salah baca atau Etsy mengoreksi.
def selisih_harian(df, kolom, maks_jarak=3):
    """df: tanggal, shop_id, <kolom>. Hasil: tanggal, shop_id, nilai = tambahan PER HARI dibanding catatan sebelumnya."""
    keluar = []
    d = df.dropna(subset=[kolom]).copy()
    d["tanggal"] = pd.to_datetime(d["tanggal"])
    for sid, g in d.sort_values("tanggal").groupby("shop_id"):
        baris = list(zip(g.drop_duplicates("tanggal", keep="last")["tanggal"], g.drop_duplicates("tanggal", keep="last")[kolom]))
        for (t0, v0), (t1, v1) in zip(baris, baris[1:]):
            jarak = (t1 - t0).days
            if 1 <= jarak <= maks_jarak and v1 - v0 >= 0:
                keluar.append({"tanggal": t1, "shop_id": sid, "nilai": float(v1 - v0) / jarak})
    return pd.DataFrame(keluar, columns=["tanggal", "shop_id", "nilai"])


def peringkat_penjualan(df, nama_toko):
    """Penjualan baru per hari untuk catatan terbaru tiap toko, terbesar dulu. nama_toko = {shop_id: nama}."""
    s = selisih_harian(df, "terjual")
    if s.empty:
        return pd.DataFrame(columns=["shop_id", "nama", "tanggal", "nilai"])
    akhir = s.sort_values("tanggal").groupby("shop_id").tail(1).copy()
    akhir["nama"] = akhir["shop_id"].map(nama_toko)
    return akhir.sort_values("nilai", ascending=False).reset_index(drop=True)[["shop_id", "nama", "tanggal", "nilai"]]


def tren_views(df, shop_id, hari=28, min_hari=7):
    """
    Views baru per hari untuk satu toko: `hari` hari terakhir vs `hari` hari sebelumnya.
    Mengembalikan dict: sekarang/sebelum (DataFrame hari_ke, nilai), total_*, n_* (jumlah hari berisi data) dan persen
    (None = data kurang: tiap jendela butuh minimal `min_hari` hari berisi data).
    """
    s = selisih_harian(df[df["shop_id"] == shop_id], "views_total")
    kosong = pd.DataFrame(columns=["hari_ke", "nilai"])
    if s.empty:
        return {"sekarang": kosong, "sebelum": kosong, "total_sekarang": None, "total_sebelum": None,
                "n_sekarang": 0, "n_sebelum": 0, "persen": None}
    akhir = s["tanggal"].max()
    batas = akhir - pd.Timedelta(days=hari)
    a = s[s["tanggal"] > batas].copy()
    b = s[(s["tanggal"] <= batas) & (s["tanggal"] > batas - pd.Timedelta(days=hari))].copy()
    a["hari_ke"] = (a["tanggal"] - batas).dt.days
    b["hari_ke"] = (b["tanggal"] - (batas - pd.Timedelta(days=hari))).dt.days
    ta, tb = float(a["nilai"].sum()), float(b["nilai"].sum())
    cukup = len(a) >= min_hari and len(b) >= min_hari
    return {"sekarang": a[["hari_ke", "nilai"]], "sebelum": b[["hari_ke", "nilai"]], "total_sekarang": ta,
            "total_sebelum": tb if len(b) else None, "n_sekarang": len(a), "n_sebelum": len(b),
            "persen": persen(ta, tb) if cukup else None}


def cek_kesehatan(listings, tag_target=13, judul_min=40):
    """
    Health Check listing satu toko (aturan tetap, bukan AI): tag kurang dari `tag_target`, ada tag satu kata
    (tanpa spasi), judul lebih pendek dari `judul_min` karakter. Mengembalikan jumlah per jenis dan daftar
    perbaikan prioritas (listing dengan masalah terbanyak dulu, lalu yang views-nya terbesar).
    """
    perbaikan = []
    n_kurang = n_satu = n_pendek = 0
    for x in listings:
        tags = [str(t).strip() for t in x.get("tags") or [] if str(t).strip()]
        masalah = []
        if len(tags) < tag_target:
            masalah.append(f"tag kurang ({len(tags)} dari {tag_target})")
            n_kurang += 1
        satu = [t for t in tags if " " not in t]
        if satu:
            masalah.append(f"{len(satu)} tag satu kata")
            n_satu += 1
        if len((x.get("judul") or "").strip()) < judul_min:
            masalah.append("judul pendek")
            n_pendek += 1
        if masalah:
            perbaikan.append({"judul": x.get("judul"), "url": x.get("url"), "views": x.get("views") or 0, "masalah": masalah})
    perbaikan.sort(key=lambda p: (-len(p["masalah"]), -p["views"]))
    return {"n_listing": len(listings), "tag_kurang": n_kurang, "tag_satu_kata": n_satu, "judul_pendek": n_pendek,
            "listing_bermasalah": len(perbaikan), "perbaikan": perbaikan}


# Cek keyword sekali jalan: "views per hari" = views / umur listing. Tidak butuh riwayat, jadi bisa langsung dibandingkan.
# Listing yang umurnya < min_umur_hari tidak dipakai (views-nya belum sempat terkumpul, hasilnya menyesatkan).
def views_per_hari(daftar, sekarang, min_umur_hari=30, min_listing=5):
    """Median views/hari dari listing yang cukup tua. `dibuat` & `sekarang` = detik sejak 1970. None = data kurang."""
    nilai = []
    for x in daftar:
        if x.get("views") is None or not x.get("dibuat"):
            continue
        umur = (sekarang - x["dibuat"]) / 86400
        if umur >= min_umur_hari:
            nilai.append(x["views"] / umur)
    return float(pd.Series(nilai).median()) if len(nilai) >= min_listing else None


def ringkas_keyword(total, daftar, sekarang):
    """Statistik satu keyword dari hasil API Etsy: persaingan (total listing), views/hari, favorit, harga (USD)."""
    harga = [x["harga"] for x in daftar if x["mata_uang"] == "USD" and x["harga"] is not None]
    fav = [x["favorit"] for x in daftar if x["favorit"] is not None]
    return {"total": total, "views_per_hari": views_per_hari(daftar, sekarang), "n": len(daftar),
            "favorit_tengah": float(pd.Series(fav).median()) if fav else None,
            "harga_tengah": float(pd.Series(harga).median()) if harga else None}


def filter_baru(daftar, sekarang, maks_hari=7):
    """Hanya listing yang PRODUKNYA dibuat dalam `maks_hari` hari terakhir (`dibuat` = waktu pembuatan asli, detik sejak 1970)."""
    batas = sekarang - maks_hari * 86400
    return [x for x in daftar if x.get("dibuat") and batas <= x["dibuat"] <= sekarang + 3600]


def tag_terkait(daftar, keyword, top=12, per_toko=False):
    """
    Tag yang paling sering dipakai listing: [(tag, jumlah)]. Tag yang sama dengan keyword dibuang.
    per_toko=True menghitung jumlah TOKO berbeda yang memakai tag itu (bukan jumlah listing), supaya satu penjual yang
    mengunggah puluhan listing bertag sama tidak mendominasi.
    """
    pemakai = {}
    for i, x in enumerate(daftar):
        siapa = (x.get("shop_id") or f"listing-{x.get('listing_id', i)}") if per_toko else i
        for t in {str(t).strip().lower() for t in x.get("tags") or []}:
            if t and t != keyword.strip().lower():
                pemakai.setdefault(t, set()).add(siapa)
    return sorted(((t, len(v)) for t, v in pemakai.items()), key=lambda kv: (-kv[1], kv[0]))[:top]


def label_populer(nilai, pembanding):
    """
    Posisi `nilai` di antara keyword pembanding. Mengembalikan (label, ikon, bagian pembanding yang lebih kecil).
    Di atas >= 2/3 pembanding = populer, 1/3 sampai 2/3 = sedang, di bawahnya = kurang populer. Pembanding < 3 = data kurang.
    """
    p = [v for v in pembanding if v is not None]
    if nilai is None or len(p) < 3:
        return "data kurang", "–", None
    bawah = sum(v < nilai for v in p) / len(p)
    if bawah >= 2 / 3:
        return "populer", "▲▲", bawah
    if bawah >= 1 / 3:
        return "sedang", "●", bawah
    return "kurang populer", "▼", bawah


# ---------------------------------------------------------------------------
# Peringkat keyword dari angka permintaan yang diisi manual / diimpor (Alura, eRank, Google Trends, dll)
# ---------------------------------------------------------------------------
# Skala tiap sumber BERBEDA (perkiraan Alura, perkiraan eRank, indeks Google 0-100), jadi peringkat dibuat per
# (sumber, platform, satuan) dan angka dari sumber berbeda TIDAK pernah dicampur atau dibandingkan.
def ke_angka(v):
    """Ubah teks seperti '1,234', '1.5K', '2M' jadi angka. Teks yang bukan angka pasti ('<10', '-', 'N/A') jadi None."""
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return None
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return float(v)
    t = str(v).strip().replace(",", "").replace(" ", "")
    kali = 1
    if t[-1:].lower() in ("k", "m"):
        kali = 1_000 if t[-1].lower() == "k" else 1_000_000
        t = t[:-1]
    try:
        hasil = float(t) * kali
    except ValueError:
        return None
    return hasil if hasil >= 0 else None


def baca_csv_permintaan(df, kolom_keyword, kolom_angka, maks=1000):
    """
    Ambil pasangan (keyword, angka) dari tabel CSV. Mengembalikan (daftar baris, jumlah baris yang dilewati).
    Baris yang angkanya tidak bisa dibaca dilewati (tidak ditebak). Keyword kembar: yang pertama dipakai.
    """
    baris, terlihat, lewat = [], set(), 0
    for kw, angka in zip(df[kolom_keyword], df[kolom_angka]):
        k = str(kw).strip().lower() if pd.notna(kw) else ""
        n = ke_angka(angka)
        if not k or n is None or k in terlihat:
            lewat += 1
            continue
        terlihat.add(k)
        baris.append({"keyword": k, "nilai": n})
    if len(baris) > maks:
        lewat += len(baris) - maks
        baris = baris[:maks]
    return baris, lewat


def peringkat_permintaan(manual, sumber, platform, satuan, top=15):
    """Angka terbaru tiap keyword untuk satu (sumber, platform, satuan), diurutkan dari terbesar, plus perubahan dari angka sebelumnya."""
    m = manual[(manual["sumber"] == sumber) & (manual["platform"] == platform) & (manual["satuan"] == satuan)]
    baris = []
    for kw, g in m.sort_values("tanggal").groupby("keyword"):
        g = g.drop_duplicates("tanggal", keep="last")
        akhir = g.iloc[-1]
        sebelum = float(g.iloc[-2]["nilai"]) if len(g) > 1 else None
        baris.append({"keyword": kw, "nilai": float(akhir["nilai"]), "tanggal": akhir["tanggal"], "sebelumnya": sebelum,
                      "persen": persen(float(akhir["nilai"]), sebelum)})
    if not baris:
        return pd.DataFrame(columns=["keyword", "nilai", "tanggal", "sebelumnya", "persen"])
    return pd.DataFrame(baris).sort_values("nilai", ascending=False).head(top).reset_index(drop=True)
