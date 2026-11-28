"""
Perhitungan tren. SEMUA dikerjakan kode biasa (pandas), bukan AI.

Aturan (angka-angkanya ada di settings.json -> "tren"):
  - Persen perubahan = (hari ini - dulu) / dulu x 100.
  - > +20%  "naik tajam" | +5..+20% "naik sedikit" | -5..+5% "stabil" | -20..-5% "turun sedikit" | < -20% "turun".
  - Yang dibandingkan hanya MEDIAN HARGA (USD) dan jumlah pesaing dari LINK SUMBER YANG SAMA.
    Jumlah listing yang diekstrak TIDAK dipakai: itu bisa berubah hanya karena Gemini menulis lebih sedikit/banyak.
  - Sampel harus cukup (min_listing_berharga) di kedua hari, kalau tidak hasilnya "data kurang" (tidak ditebak).
"""
import pandas as pd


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
