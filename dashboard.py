"""
Dashboard web. Jalankan:  streamlit run dashboard.py
Semua angka perbandingan dihitung oleh hitung.py (kode biasa), bukan AI.
"""
import altair as alt
import pandas as pd
import streamlit as st

import db
import hitung
import tavily_client
from data_contoh import buat_contoh

st.set_page_config(page_title="Bot Tren Marketplace", page_icon="📈", layout="wide")

# Warna platform TETAP per platform (tidak bergeser kalau filter berubah). Sudah divalidasi (terang & gelap).
PLATFORM = ["etsy", "vgen", "fiverr", "upwork"]
WARNA_SERI = {"terang": ["#257de0", "#f47230", "#00b894", "#f2a600"],
              "gelap": ["#338ced", "#e76624", "#00a888", "#d28e05"]}
WARNA_TEKS = {"terang": {"naik": "#006c10", "turun": "#dc3c3d", "netral": "#666666"},
              "gelap": {"naik": "#53c556", "turun": "#dc3c3d", "netral": "#9c9c9c"}}

peng = tavily_client.baca_pengaturan()
tren = peng["tren"]
tema = "gelap" if getattr(getattr(st.context, "theme", None), "type", "light") == "dark" else "terang"
C, SERI = WARNA_TEKS[tema], WARNA_SERI[tema]


# ---------------------------------------------------------------------------
# Mengambil data dari database
# ---------------------------------------------------------------------------
def ambil(c, sql):
    cur = c.execute(sql)
    return pd.DataFrame(cur.fetchall(), columns=[d.name for d in cur.description])


def jadi_angka(df, kolom):
    for k in kolom:
        df[k] = pd.to_numeric(df[k].map(lambda v: None if v is None else float(v)), errors="coerce")


@st.cache_data(ttl=300, show_spinner="Mengambil data dari database ...")
def muat_nyata():
    with db.koneksi() as c:
        snap = ambil(c, """SELECT id, tanggal, diambil_pada, keyword, platform, total_layanan, total_layanan_url,
                                  total_layanan_label, ringkasan FROM snapshot""")
        lst = ambil(c, """SELECT snapshot_id, judul, harga, harga_asli, mata_uang, jenis_harga, diskon_persen,
                                 terjual, rating, jumlah_ulasan, tanggal_listing, sumber_url, kutipan, label FROM listing""")
        baru = ambil(c, "SELECT tanggal, niche, keyword, sumber_url, kutipan FROM keyword_baru ORDER BY tanggal DESC, id DESC LIMIT 50")
        gagal = ambil(c, """SELECT waktu, layanan, keyword, platform, pesan FROM log_pemakaian
                            WHERE status = 'gagal' ORDER BY id DESC LIMIT 10""")
    snap["tanggal"] = pd.to_datetime(snap["tanggal"])
    jadi_angka(snap, ["total_layanan"])
    jadi_angka(lst, ["harga", "harga_asli", "diskon_persen", "terjual", "rating", "jumlah_ulasan"])
    return {"snap": snap, "lst": lst, "baru": baru, "gagal": gagal,
            "kredit_bulan": db.kredit_tavily(True), "kredit_hari": db.kredit_tavily(False)}


try:
    nyata = muat_nyata()
except db.DbError as e:
    st.error(f"Tidak bisa membuka database: {e}")
    st.stop()

hari_nyata = nyata["snap"]["tanggal"].nunique()

# ---------------------------------------------------------------------------
# Kepala halaman + filter (satu baris di atas grafik)
# ---------------------------------------------------------------------------
st.title("Bot Tren Marketplace")
st.caption("Pantauan harga & pesaing jasa ilustrasi/VTuber di Etsy, VGen, Fiverr, dan Upwork. "
           "Semua angka punya link sumber dan dihitung oleh kode biasa.")

f1, f2, f3 = st.columns([2, 3, 3])
keyword = f1.selectbox("Keyword", peng["keywords"])
pilih_plat = f2.multiselect("Platform", PLATFORM, default=PLATFORM)
contoh = f3.toggle("Pakai DATA CONTOH (simulasi)", value=hari_nyata < 8,
                   help="Untuk melihat tampilan sebelum ada riwayat 30 hari. Tidak mengubah database.")

if contoh:
    snap, lst = buat_contoh(peng["keywords"], PLATFORM)
    st.warning("**DATA CONTOH.** Tabel dan grafik di bawah adalah simulasi untuk melihat tampilan, "
               "**bukan data pasar nyata**. Matikan sakelar di atas untuk melihat data nyata.", icon="⚠️")
else:
    snap, lst = nyata["snap"], nyata["lst"]
    if snap.empty:
        st.info("Database masih kosong. Jalankan `python run_daily.py` dulu.")
        st.stop()
    if hari_nyata < 8:
        st.info(f"Baru **{hari_nyata} hari** data nyata. Perbandingan 7 hari baru bisa dihitung setelah ada snapshot "
                "sekitar 7 hari lalu, dan 30 hari setelah sekitar 30 hari. Sampai itu, kolom perbandingan "
                "menampilkan **data kurang** (bukan angka tebakan).")

if not pilih_plat:
    st.info("Pilih minimal satu platform.")
    st.stop()

t1, t2, t3, t4 = st.columns(4)
t1.metric("Data terakhir", snap["tanggal"].max().strftime("%d %b %Y"))
t2.metric("Hari data tersedia", snap["tanggal"].nunique())
t3.metric("Kredit Tavily hari ini", f"{nyata['kredit_hari']} / {peng['max_searches_per_day']}")
t4.metric("Kredit Tavily bulan ini", f"{nyata['kredit_bulan']} / {peng['batas_kredit_bulanan']}")

ring = hitung.ringkasan(snap, lst, tren)
ring = ring[ring["platform"].isin(pilih_plat)].copy()
ring["platform"] = pd.Categorical(ring["platform"], categories=PLATFORM, ordered=True)
ring = ring.sort_values(["keyword", "platform"])


def teks_perubahan(persen, label, ikon):
    if pd.isna(persen):
        return "– data kurang"
    bulat = round(persen)
    return f"{ikon} {bulat:+d}% · {label}" if bulat else f"{ikon} 0% · {label}"  # hindari tampilan "-0%"


def warna_label(v):
    """Warna + ikon (▲▼●) dipakai bersama: makna tidak hanya bergantung pada warna."""
    if v.startswith("▲"):
        return f"color: {C['naik']}; font-weight: 600"
    if v.startswith("▼"):
        return f"color: {C['turun']}; font-weight: 600"
    return f"color: {C['netral']}"


# ---------------------------------------------------------------------------
# 1. Tabel harga: hari ini vs 7 vs 30 hari lalu
# ---------------------------------------------------------------------------
st.subheader("Harga: hari ini vs 7 vs 30 hari lalu")
st.caption("Median harga listing (USD). Hanya USD, bukan tarif per jam, bukan anggaran lowongan klien. "
           f"Butuh minimal {tren['min_listing_berharga']} listing berharga di kedua hari. "
           f"Naik/turun tajam = lebih dari {tren['tajam_persen']}%, stabil = dalam ±{tren['stabil_persen']}%.")
harga = pd.DataFrame({
    "Keyword": ring["keyword"], "Platform": ring["platform"].astype(str),
    "Hari ini": ring["median_hari_ini"], "7 hari lalu": ring["dulu_7"], "30 hari lalu": ring["dulu_30"],
    "Δ 7 hari": [teks_perubahan(p, l, i) for p, l, i in zip(ring["persen_7"], ring["label_7"], ring["ikon_7"])],
    "Δ 30 hari": [teks_perubahan(p, l, i) for p, l, i in zip(ring["persen_30"], ring["label_30"], ring["ikon_30"])],
    "Sampel hari ini": [f"{n}" if n >= tren["min_listing_berharga"] else f"{n} ⚠ sedikit" for n in ring["n"]],
})
usd = st.column_config.NumberColumn(format="$%.2f")
st.dataframe(harga.style.map(warna_label, subset=["Δ 7 hari", "Δ 30 hari"]), hide_index=True, width="stretch",
             column_config={"Hari ini": usd, "7 hari lalu": usd, "30 hari lalu": usd})

# ---------------------------------------------------------------------------
# 2. Tabel pesaing (jumlah layanan) - hanya yang punya sumbernya
# ---------------------------------------------------------------------------
if "pesaing" in ring and ring["pesaing"].notna().any():
    st.subheader("Pesaing: jumlah layanan yang tersedia")
    st.caption("Hanya dibandingkan dengan hari yang memakai link sumber yang SAMA. Kalau halaman sumbernya berganti, "
               "hasilnya 'data kurang' (bukan pasar yang tiba-tiba berubah).")
    p = ring[ring["pesaing"].notna()]
    tabel_p = pd.DataFrame({
        "Keyword": p["keyword"], "Platform": p["platform"].astype(str), "Hari ini": p["pesaing"],
        "7 hari lalu": p["pesaing_dulu_7"], "30 hari lalu": p["pesaing_dulu_30"],
        "Δ 7 hari": [teks_perubahan(a, b, c) for a, b, c in zip(p["pesaing_persen_7"], p["pesaing_label_7"], p["pesaing_ikon_7"])],
        "Δ 30 hari": [teks_perubahan(a, b, c) for a, b, c in zip(p["pesaing_persen_30"], p["pesaing_label_30"], p["pesaing_ikon_30"])],
        "Sumber": p["pesaing_url"],
    })
    angka = st.column_config.NumberColumn(format="%d")
    st.dataframe(tabel_p.style.map(warna_label, subset=["Δ 7 hari", "Δ 30 hari"]), hide_index=True, width="stretch",
                 column_config={"Hari ini": angka, "7 hari lalu": angka, "30 hari lalu": angka,
                                "Sumber": st.column_config.LinkColumn(display_text="buka sumber ↗")})


# ---------------------------------------------------------------------------
# 3. Grafik tren untuk keyword terpilih
# ---------------------------------------------------------------------------
def grafik(df, judul_y, mulai_dari_nol=False):
    """Garis 2px per platform, titik, label langsung di ujung garis, legend (kalau >1 seri), dan tooltip saat hover."""
    ada = [p for p in PLATFORM if p in set(df["platform"])]
    skala = alt.Scale(domain=ada, range=[SERI[PLATFORM.index(p)] for p in ada])
    # Jumlah (pesaing) mulai dari nol: selisih 1% tidak boleh tampak seperti lonjakan.
    dasar = alt.Chart(df).encode(
        x=alt.X("tanggal:T", title=None, axis=alt.Axis(format="%d %b", labelOverlap=True)),
        y=alt.Y("nilai:Q", title=judul_y, scale=alt.Scale(zero=mulai_dari_nol)),
        color=alt.Color("platform:N", scale=skala,
                        legend=alt.Legend(title=None, orient="top", symbolType="stroke") if len(ada) > 1 else None),
    )
    sorot = alt.selection_point(fields=["tanggal"], nearest=True, on="pointerover", clear="pointerout", empty=False)
    garis = dasar.mark_line(strokeWidth=2)
    titik = dasar.mark_point(filled=True, size=60, opacity=1)
    # lapisan tak terlihat yang lebih besar dari titik: sasaran hover yang mudah kena + tooltip
    sasaran = dasar.mark_point(size=500, opacity=0).add_params(sorot).encode(
        tooltip=[alt.Tooltip("platform:N", title="Platform"), alt.Tooltip("tanggal:T", title="Tanggal", format="%d %b %Y"),
                 alt.Tooltip("nilai:Q", title=judul_y, format=",.2f"), alt.Tooltip("n:Q", title="Sampel")])
    garis_bantu = alt.Chart(df).mark_rule(color=C["netral"], strokeWidth=1, opacity=0.6).encode(x="tanggal:T").transform_filter(sorot)
    akhir = df.sort_values("tanggal").groupby("platform", observed=True).tail(1)
    label = alt.Chart(akhir).mark_text(align="left", dx=10, fontSize=12, color=C["netral"]).encode(
        x="tanggal:T", y="nilai:Q", text="platform:N")
    return alt.layer(garis, titik, sasaran, garis_bantu, label).properties(height=340, padding={"right": 60})


st.subheader(f"Tren: {keyword}")
med = hitung.seri_median(snap, lst)
d = med[(med["keyword"] == keyword) & med["platform"].isin(pilih_plat) & (med["n"] >= tren["min_listing_berharga"])]
if d.empty:
    st.info("Belum ada hari dengan sampel cukup untuk keyword dan platform ini.")
else:
    st.caption("Median harga per hari (USD). Arahkan kursor ke titik untuk melihat angka dan jumlah sampel.")
    st.altair_chart(grafik(d, "Median harga (USD)"), width="stretch")
    with st.expander("Lihat sebagai tabel"):
        st.dataframe(d.pivot(index="tanggal", columns="platform", values="nilai").sort_index(ascending=False)
                     .style.format("${:.2f}", na_rep="–"), width="stretch")

# pesaing: hanya dari link sumber yang sama dengan snapshot terbaru
bagian = []
for pl in pilih_plat:
    s = snap[(snap["keyword"] == keyword) & (snap["platform"] == pl)].sort_values("tanggal")
    if s.empty or not isinstance(s["total_layanan_url"].iloc[-1], str):
        continue
    sama = s[(s["total_layanan_url"] == s["total_layanan_url"].iloc[-1]) & s["total_layanan"].notna()]
    bagian.append(pd.DataFrame({"platform": pl, "tanggal": sama["tanggal"], "nilai": sama["total_layanan"], "n": 1}))
if bagian:
    st.markdown("**Jumlah layanan (pesaing)**")
    st.altair_chart(grafik(pd.concat(bagian), "Jumlah layanan", mulai_dari_nol=True), width="stretch")

# ---------------------------------------------------------------------------
# 4. Rincian listing terbaru + link sumber untuk setiap angka
# ---------------------------------------------------------------------------
st.subheader("Rincian listing terbaru")
st.caption("Setiap baris punya link sumber dan kutipan teks aslinya. Label 'data nyata' = angkanya tertulis di sumber "
           "dan lolos pemeriksaan kode; 'perkiraan' = tanpa angka bersumber.")
pl_detail = st.selectbox("Platform", pilih_plat, key="detail")
s = snap[(snap["keyword"] == keyword) & (snap["platform"] == pl_detail)]
if s.empty:
    st.info("Belum ada snapshot untuk kombinasi ini.")
else:
    terbaru = s.loc[s["tanggal"].idxmax()]
    rinci = lst[lst["snapshot_id"] == terbaru["id"]].sort_values("harga", na_position="last")
    st.caption(f"Snapshot {terbaru['tanggal'].strftime('%d %b %Y')} · {len(rinci)} listing")
    st.dataframe(
        rinci[["judul", "harga", "mata_uang", "jenis_harga", "diskon_persen", "terjual", "rating", "label", "sumber_url", "kutipan"]],
        hide_index=True, width="stretch",
        column_config={"judul": "Judul", "harga": st.column_config.NumberColumn("Harga", format="%.2f"),
                       "mata_uang": "Mata uang", "jenis_harga": "Jenis harga",
                       "diskon_persen": st.column_config.NumberColumn("Diskon %", format="%d"),
                       "terjual": st.column_config.NumberColumn("Terjual", format="%d"),
                       "rating": "Rating", "label": "Label",
                       "sumber_url": st.column_config.LinkColumn("Sumber", display_text="buka ↗"),
                       "kutipan": "Kutipan dari sumber"})

# ---------------------------------------------------------------------------
# 5. Keyword baru, pemakaian kredit, error  (selalu data nyata dari database)
# ---------------------------------------------------------------------------
st.subheader("Kandidat keyword baru")
st.caption("Label: perkiraan. Disebut populer di sumbernya, tetapi ini bukan bukti sedang naik. Pakai sebagai ide.")
if nyata["baru"].empty:
    st.info("Belum ada kandidat.")
else:
    st.dataframe(nyata["baru"], hide_index=True, width="stretch",
                 column_config={"tanggal": "Tanggal", "niche": "Niche", "keyword": "Keyword",
                                "sumber_url": st.column_config.LinkColumn("Sumber", display_text="buka ↗"),
                                "kutipan": "Kutipan dari sumber"})

st.subheader("Pemakaian & error")
st.progress(min(1.0, nyata["kredit_bulan"] / peng["batas_kredit_bulanan"]),
            text=f"Kredit Tavily bulan ini (menurut catatan bot): {nyata['kredit_bulan']} dari {peng['batas_kredit_bulanan']}. "
                 "Angka pasti ada di dashboard Tavily.")
if nyata["kredit_bulan"] >= peng["peringatan_kredit_bulanan"]:
    st.warning("Kredit bulan ini mendekati batas.")
if nyata["gagal"].empty:
    st.success("Tidak ada error tercatat.")
else:
    st.caption("10 error terakhir")
    st.dataframe(nyata["gagal"], hide_index=True, width="stretch")
