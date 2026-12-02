"""
Dashboard web. Jalankan:  streamlit run dashboard.py
Semua angka perbandingan dihitung oleh hitung.py (kode biasa), bukan AI.
"""
import html

import altair as alt
import pandas as pd
import streamlit as st

import time

import requests

import db
import etsy_client
import hitung
import tavily_client
from data_contoh import buat_contoh

st.set_page_config(page_title="Bot Tren Marketplace", layout="wide")

# Warna platform TETAP per platform (tidak bergeser kalau filter berubah). Sudah divalidasi (terang & gelap).
PLATFORM = ["etsy", "vgen", "fiverr", "upwork"]
NAMA = {"etsy": "Etsy", "vgen": "VGen", "fiverr": "Fiverr", "upwork": "Upwork"}
WARNA_SERI = {"terang": ["#257de0", "#f47230", "#00b894", "#f2a600"],
              "gelap": ["#338ced", "#e76624", "#00a888", "#d28e05"]}
WARNA_TEKS = {"terang": {"naik": "#006c10", "turun": "#dc3c3d", "netral": "#666666"},
              "gelap": {"naik": "#53c556", "turun": "#dc3c3d", "netral": "#9c9c9c"}}
JENIS_HARGA = {"tetap": "harga pasti", "mulai_dari": "mulai dari", "per_jam": "per jam"}

peng = tavily_client.baca_pengaturan()
tren = peng["tren"]
MIN_N = tren["min_listing_berharga"]
tema = "gelap" if getattr(getattr(st.context, "theme", None), "type", "light") == "dark" else "terang"
C, SERI = WARNA_TEKS[tema], WARNA_SERI[tema]
warna_platform = lambda p: SERI[PLATFORM.index(p)]  # noqa: E731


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
    db.buat_tabel()  # memastikan tabel baru (mis. permintaan_manual) ada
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


@st.cache_data(ttl=300, show_spinner=False)
def muat_etsy():
    """Listing teratas dari API resmi Etsy (diisi bot harian)."""
    with db.koneksi() as c:
        d = ambil(c, "SELECT tanggal, keyword, listing_id, judul, url, harga, mata_uang, views, favorit FROM etsy_listing")
    d["tanggal"] = pd.to_datetime(d["tanggal"])
    jadi_angka(d, ["harga", "views", "favorit"])
    return d


@st.cache_data(ttl=600, show_spinner=False)
def cek_etsy(keyword, jumlah):
    """Pencarian langsung ke API Etsy untuk 1 keyword (disimpan 10 menit supaya klik berulang tidak memakai jatah)."""
    total, daftar = etsy_client.cari_keyword(keyword, jumlah)
    return {"total": total, "daftar": daftar, "waktu": time.time()}


@st.cache_data(ttl=3600, show_spinner="Mengambil keyword pembanding dari Etsy ...")
def pembanding_etsy(keywords, jumlah):
    """Views/hari tiap keyword pantauan, dihitung dengan cara yang sama persis dengan keyword yang dicari."""
    hasil, sekarang = {}, time.time()
    for kw in keywords:
        try:
            hasil[kw] = hitung.views_per_hari(etsy_client.listing_teratas(kw, jumlah), sekarang)
        except (etsy_client.EtsyError, requests.RequestException):
            hasil[kw] = None
    return hasil


def muat_permintaan():
    """Angka permintaan manual (tidak di-cache supaya yang baru disimpan langsung tampil)."""
    with db.koneksi() as c:
        d = ambil(c, "SELECT id, tanggal, keyword, platform, nilai, satuan, sumber, catatan FROM permintaan_manual "
                     "ORDER BY tanggal DESC, id DESC")
    d["tanggal"] = pd.to_datetime(d["tanggal"])
    jadi_angka(d, ["nilai"])
    return d


try:
    nyata = muat_nyata()
except db.DbError as e:
    st.error(f"Tidak bisa membuka database: {e}")
    st.stop()

hari_nyata = nyata["snap"]["tanggal"].nunique()

# ---------------------------------------------------------------------------
# Gaya halaman (angka rata kanan, tabel peta harga). Warna mengikuti tema terang/gelap.
# ---------------------------------------------------------------------------
GARIS = "rgba(128,128,128,0.30)"
st.markdown(f"""<style>
.stApp h1 {{ font-size: 2rem; letter-spacing: -0.01em; }}
.stApp h3 {{ margin-top: 0.4rem; }}
[data-testid="stCaptionContainer"] p {{ font-size: 0.92rem; line-height: 1.5; }}
.peta-bungkus {{ overflow-x: auto; margin: 0.25rem 0 0.5rem; }}
table.peta {{ width: 100%; border-collapse: collapse; font-variant-numeric: tabular-nums; }}
table.peta th {{ text-align: left; font-weight: 600; font-size: 0.95rem; padding: 0.6rem 0.9rem; white-space: nowrap; }}
table.peta thead th {{ border-bottom: 3px solid {GARIS}; }}
table.peta th.kw {{ font-weight: 600; min-width: 11rem; border-bottom: 1px solid {GARIS}; }}
table.peta td {{ padding: 0.65rem 0.9rem; border-bottom: 1px solid {GARIS}; vertical-align: top; min-width: 8.5rem; }}
table.peta .angka {{ font-size: 1.3rem; font-weight: 650; line-height: 1.2; }}
table.peta .redup {{ color: {C['netral']}; }}
table.peta .sub {{ font-size: 0.82rem; color: {C['netral']}; margin-top: 0.15rem; }}
table.peta .delta {{ font-size: 0.88rem; margin-top: 0.2rem; white-space: nowrap; font-weight: 600; }}
table.peta .delta .w {{ color: {C['netral']}; font-weight: 400; display: inline-block; min-width: 4rem; }}
.legenda {{ font-size: 0.88rem; color: {C['netral']}; }}
</style>""", unsafe_allow_html=True)


# ---------------------------------------------------------------------------
# Penyaji kecil
# ---------------------------------------------------------------------------
BULAN = ["Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des"]


def tgl(ts, tahun=True):
    """Tanggal berbahasa Indonesia, mis. '04 Des 2026' (format %b bawaan memakai bahasa Inggris)."""
    return f"{ts.day:02d} {BULAN[ts.month - 1]}" + (f" {ts.year}" if tahun else "")


def usd(x):
    return "–" if pd.isna(x) else f"${x:,.2f}"


def teks_perubahan(persen, label, ikon):
    if pd.isna(persen):
        return "– belum bisa dibandingkan"
    bulat = round(persen)
    return f"{ikon} {bulat:+d}% · {label}" if bulat else f"{ikon} 0% · {label}"  # hindari tampilan "-0%"


def warna_label(v):
    """Warna + ikon (▲▼●) dipakai bersama: makna tidak hanya bergantung pada warna."""
    if v.startswith("▲"):
        return f"color: {C['naik']}; font-weight: 600"
    if v.startswith("▼"):
        return f"color: {C['turun']}; font-weight: 600"
    return f"color: {C['netral']}"


def _delta_html(nama, persen, ikon):
    if pd.isna(persen):
        return f'<div class="delta redup"><span class="w">{nama}</span> –</div>'
    warna = C["naik"] if ikon.startswith("▲") else C["turun"] if ikon.startswith("▼") else C["netral"]
    bulat = round(persen)
    return (f'<div class="delta" style="color:{warna}"><span class="w">{nama}</span> '
            f'{ikon} {f"{bulat:+d}" if bulat else "0"}%</div>')


def _sel_html(r, ada_banding):
    if r is None:
        return '<td class="redup">–<div class="sub">belum ada data</div></td>'
    if pd.isna(r.median_hari_ini):
        return '<td><div class="angka redup">–</div><div class="sub">tidak ada harga</div></td>'
    sedikit = r.n < MIN_N
    if sedikit:
        return (f'<td><div class="angka redup">{usd(r.median_hari_ini)}</div>'
                f'<div class="sub">hanya {r.n} listing</div></td>')
    delta = (_delta_html("7 hari", r.persen_7, r.ikon_7) + _delta_html("30 hari", r.persen_30, r.ikon_30)) if ada_banding else ""
    return f'<td><div class="angka">{usd(r.median_hari_ini)}</div>{delta}</td>'


def peta_html(ring, keywords, platforms, ada_banding):
    """Tabel keyword (baris) x platform (kolom). Satu sel = satu angka besar, panah hanya bila bisa dihitung."""
    ada = {(r.keyword, r.platform): r for r in ring.itertuples()}
    kepala = "".join(f'<th scope="col" style="border-bottom-color:{warna_platform(p)}">{NAMA[p]}</th>' for p in platforms)
    baris = "".join(
        f'<tr><th scope="row" class="kw">{html.escape(kw)}</th>'
        + "".join(_sel_html(ada.get((kw, p)), ada_banding) for p in platforms) + "</tr>"
        for kw in keywords)
    return (f'<div class="peta-bungkus"><table class="peta"><thead><tr><th scope="col">Keyword</th>{kepala}</tr></thead>'
            f"<tbody>{baris}</tbody></table></div>")


def grafik(df, judul_y, mulai_dari_nol=False):
    """Garis 2px per platform, titik, label langsung di ujung garis, legend (kalau >1 seri), dan tooltip saat hover."""
    df = df.assign(nama=df["platform"].map(lambda x: NAMA.get(x, x)))
    ada = [p for p in PLATFORM if p in set(df["platform"])]
    skala = alt.Scale(domain=[NAMA[p] for p in ada], range=[warna_platform(p) for p in ada])
    # Jumlah (pesaing) mulai dari nol: selisih 1% tidak boleh tampak seperti lonjakan.
    dasar = alt.Chart(df).encode(
        x=alt.X("tanggal:T", title=None, axis=alt.Axis(format="%d %b", labelOverlap=True)),
        y=alt.Y("nilai:Q", title=judul_y, scale=alt.Scale(zero=mulai_dari_nol)),
        color=alt.Color("nama:N", scale=skala,
                        legend=alt.Legend(title=None, orient="top", symbolType="stroke") if len(ada) > 1 else None),
    )
    sorot = alt.selection_point(fields=["tanggal"], nearest=True, on="pointerover", clear="pointerout", empty=False)
    garis = dasar.mark_line(strokeWidth=2)
    titik = dasar.mark_point(filled=True, size=60, opacity=1)
    # lapisan tak terlihat yang lebih besar dari titik: sasaran hover yang mudah kena + tooltip
    sasaran = dasar.mark_point(size=500, opacity=0).add_params(sorot).encode(
        tooltip=[alt.Tooltip("nama:N", title="Platform"), alt.Tooltip("tanggal:T", title="Tanggal", format="%d %b %Y"),
                 alt.Tooltip("nilai:Q", title=judul_y, format=",.2f"), alt.Tooltip("n:Q", title="Listing dipakai")])
    garis_bantu = alt.Chart(df).mark_rule(color=C["netral"], strokeWidth=1, opacity=0.6).encode(x="tanggal:T").transform_filter(sorot)
    akhir = df.sort_values("tanggal").groupby("platform", observed=True).tail(1).sort_values("nilai").copy()
    jarak = max(df["nilai"].max() - df["nilai"].min(), 1e-9) * 0.07  # jarak minimal antar label (satuan data)
    y_label, sebelumnya = [], None
    for v in akhir["nilai"]:  # geser label ke atas bila terlalu dekat dengan label di bawahnya
        sebelumnya = v if sebelumnya is None else max(v, sebelumnya + jarak)
        y_label.append(sebelumnya)
    akhir["y_label"] = y_label
    label = alt.Chart(akhir).mark_text(align="left", dx=10, fontSize=12, color=C["netral"]).encode(
        x="tanggal:T", y="y_label:Q", text="nama:N")
    return alt.layer(garis, titik, sasaran, garis_bantu, label).properties(height=340, padding={"right": 60})


def grafik_batang(df):
    """Perbandingan harga tengah HARI INI antar platform: satu batang per platform, angka tertulis di ujung batang."""
    urut = [NAMA[p] for p in PLATFORM if p in set(df["platform"])]
    skala = alt.Scale(domain=urut, range=[warna_platform(p) for p in PLATFORM if p in set(df["platform"])])
    dasar = alt.Chart(df).encode(
        y=alt.Y("nama:N", sort=urut, title=None, axis=alt.Axis(labelFontSize=13, labelLimit=200)),
        x=alt.X("nilai:Q", title="Harga tengah (USD)", scale=alt.Scale(zero=True)),
        color=alt.Color("nama:N", scale=skala, legend=None))
    batang = dasar.mark_bar(cornerRadiusEnd=4, size=26)
    angka = dasar.mark_text(align="left", dx=8, fontSize=13).encode(text="teks:N", color=alt.value(C["netral"]))
    return alt.layer(batang, angka).properties(height=60 * len(urut), padding={"right": 160})


# ---------------------------------------------------------------------------
# Kepala halaman + filter (satu baris)
# ---------------------------------------------------------------------------
st.title("Bot Tren Marketplace")
st.caption("Pantauan harga dan jumlah pesaing jasa ilustrasi/VTuber di Etsy, VGen, Fiverr, dan Upwork. "
           "Setiap angka punya link sumber dan dihitung oleh kode biasa.")

f1, f2, f3 = st.columns([2, 3, 3])
keyword = f1.selectbox("Keyword", peng["keywords"])
pilih_plat = f2.multiselect("Platform", PLATFORM, default=PLATFORM, format_func=NAMA.get)
contoh = f3.toggle("Pakai DATA CONTOH (simulasi)", value=hari_nyata < 8,
                   help="Untuk melihat tampilan sebelum ada riwayat 30 hari. Tidak mengubah database.")

if contoh:
    snap, lst = buat_contoh(peng["keywords"], PLATFORM)
    st.warning("**DATA CONTOH.** Harga, perubahan, dan grafik di bawah adalah simulasi untuk melihat tampilan, "
               "**bukan data pasar nyata**. Matikan sakelar di atas untuk melihat data nyata.",
               icon=":material/science:")
else:
    snap, lst = nyata["snap"], nyata["lst"]
    if snap.empty:
        st.info("Database masih kosong. Jalankan `python run_daily.py` dulu.")
        st.stop()

if not pilih_plat:
    st.info("Pilih minimal satu platform.")
    st.stop()

st.caption(f"Data terakhir: {tgl(snap['tanggal'].max())} · {snap['tanggal'].nunique()} hari data · "
           f"Kredit Tavily bulan ini: {nyata['kredit_bulan']} dari {peng['batas_kredit_bulanan']}")

ring = hitung.ringkasan(snap, lst, tren)
ring = ring[ring["platform"].isin(pilih_plat)].copy()
platforms = [p for p in PLATFORM if p in pilih_plat]
ada_banding = bool(ring[["persen_7", "persen_30"]].notna().any().any())

tab_ringkas, tab_tren, tab_minta, tab_listing, tab_sistem = st.tabs(
    ["Ringkasan", "Tren harga", "Permintaan", "Listing dan sumber", "Sistem"])

# ===========================================================================
# TAB 1: Ringkasan
# ===========================================================================
with tab_ringkas:
    st.markdown("### Harga tengah per keyword (USD)")
    st.caption("Angka besar = harga tengah hari ini: separuh listing lebih murah, separuh lebih mahal. "
               "Panah = perubahan dibanding sekitar 7 dan 30 hari lalu.")

    awal, akhir = snap["tanggal"].min(), snap["tanggal"].max()
    terkunci = [(h, (akhir - awal).days, h - tren[f"toleransi_hari_{h}"]) for h in (7, 30)
                if (akhir - awal).days < h - tren[f"toleransi_hari_{h}"]]
    if terkunci and not ada_banding:
        with st.container(border=True):
            st.markdown(f"**Baru {snap['tanggal'].nunique()} hari data**, jadi panah perubahan belum bisa ditampilkan. "
                        "Harga hari ini tetap bisa dipakai. Panah akan muncul sendiri seiring bot berjalan tiap hari.")
            for h, sudah, perlu in terkunci:
                buka = awal + pd.Timedelta(days=perlu)
                st.progress(min(1.0, sudah / perlu), text=f"Perbandingan {h} hari terbuka sekitar {tgl(buka)}")

    if ada_banding:
        kandidat = ring[(ring["n"] >= MIN_N) & ring["persen_7"].notna()].copy()
        naik = kandidat[kandidat["persen_7"] > tren["stabil_persen"]].nlargest(3, "persen_7")
        turun = kandidat[kandidat["persen_7"] < -tren["stabil_persen"]].nsmallest(3, "persen_7")
        kn, kt = st.columns(2)
        for kol, judul, df_ in ((kn, "Paling naik dalam 7 hari", naik), (kt, "Paling turun dalam 7 hari", turun)):
            with kol, st.container(border=True):
                st.markdown(f"**{judul}**")
                if df_.empty:
                    st.caption("Tidak ada yang berubah lebih dari %d%%." % tren["stabil_persen"])
                for r in df_.itertuples():
                    warna = C["naik"] if r.persen_7 > 0 else C["turun"]
                    st.markdown(
                        f'<span style="color:{warna};font-weight:650">{r.ikon_7} {round(r.persen_7):+d}%</span> &nbsp;'
                        f'{html.escape(r.keyword)} <span class="legenda">di {NAMA[r.platform]}, kini {usd(r.median_hari_ini)}</span>',
                        unsafe_allow_html=True)

    keywords_tampil = [k for k in peng["keywords"]]
    st.markdown(peta_html(ring, keywords_tampil, platforms, ada_banding), unsafe_allow_html=True)
    st.markdown(
        '<div class="legenda">▲▲ naik tajam (lebih dari %d%%) · ▲ naik sedikit · ● stabil (dalam ±%d%%) · ▼ turun sedikit · '
        '▼▼ turun (lebih dari %d%%) · abu-abu = listing masih sedikit, baru gambaran kasar</div>'
        % (tren["tajam_persen"], tren["stabil_persen"], tren["tajam_persen"]), unsafe_allow_html=True)

    with st.expander("Istilah yang dipakai di halaman ini"):
        st.markdown(f"""
- **Listing**: satu produk atau jasa yang dijual di sebuah platform.
- **Harga tengah (median)**: urutkan semua harga dari yang termurah, lalu ambil yang di tengah. Lebih tahan terhadap
  satu harga yang sangat murah atau sangat mahal dibanding rata-rata.
- **Listing dipakai**: jumlah listing yang terbaca bot hari itu dan punya harga dalam USD. Kalau kurang dari {MIN_N},
  angkanya hanya gambaran kasar dan tidak dibandingkan.
- **Perubahan 7 / 30 hari**: harga tengah hari ini dibanding sekitar 7 atau 30 hari lalu.
- **Jumlah jasa serupa (pesaing)**: banyaknya jasa untuk keyword itu yang tertulis di halaman platform. Hanya dibandingkan
  antar hari kalau halaman sumbernya sama.
- **Penjualan baru**: selisih jumlah terjual untuk produk yang sama dari satu hari ke hari lain (hanya VGen).
- **data nyata / perkiraan**: *data nyata* = angkanya tertulis di sumber dan lolos pemeriksaan kode. *Perkiraan* = kesimpulan
  tanpa angka bersumber.
""")

# ===========================================================================
# TAB 2: Tren harga (untuk keyword terpilih)
# ===========================================================================
with tab_tren:
    st.markdown(f"### {keyword}")
    r_kw = ring[ring["keyword"] == keyword].copy()
    r_kw["platform"] = pd.Categorical(r_kw["platform"], categories=PLATFORM, ordered=True)
    r_kw = r_kw.sort_values("platform")

    st.markdown("**Harga tengah hari ini, per platform**")
    ada_harga = r_kw[r_kw["median_hari_ini"].notna()]
    if ada_harga.empty:
        st.info("Belum ada harga yang terbaca untuk keyword ini di platform yang dipilih.")
    else:
        bar = pd.DataFrame({
            "platform": ada_harga["platform"].astype(str), "nama": [NAMA[p] for p in ada_harga["platform"]],
            "nilai": ada_harga["median_hari_ini"],
            "teks": [f"{usd(v)} · {n} listing" + (" (sedikit)" if n < MIN_N else "")
                     for v, n in zip(ada_harga["median_hari_ini"], ada_harga["n"])]})
        st.altair_chart(grafik_batang(bar), width="stretch")

    st.markdown("**Perubahan dari waktu ke waktu**")
    med = hitung.seri_median(snap, lst)
    d = med[(med["keyword"] == keyword) & med["platform"].isin(pilih_plat) & (med["n"] >= MIN_N)]
    if d.empty or d.groupby("platform")["tanggal"].nunique().max() < 2:
        st.caption("Grafik garis muncul setelah ada minimal 2 hari data dengan listing yang cukup. "
                   "Sementara itu, lihat perbandingan antar platform di atas.")
    else:
        st.altair_chart(grafik(d, "Harga tengah (USD)"), width="stretch")
        with st.expander("Lihat sebagai tabel"):
            st.dataframe(d.pivot(index="tanggal", columns="platform", values="nilai").sort_index(ascending=False)
                         .style.format("${:.2f}", na_rep="–"), width="stretch")

    st.markdown("**Detail per platform**")
    tabel = pd.DataFrame({
        "Platform": [NAMA[p] for p in r_kw["platform"]],
        "Hari ini": [usd(v) for v in r_kw["median_hari_ini"]],
        "7 hari lalu": [usd(v) for v in r_kw["dulu_7"]],
        "30 hari lalu": [usd(v) for v in r_kw["dulu_30"]],
        "Perubahan 7 hari": [teks_perubahan(p, l, i) for p, l, i in zip(r_kw["persen_7"], r_kw["label_7"], r_kw["ikon_7"])],
        "Perubahan 30 hari": [teks_perubahan(p, l, i) for p, l, i in zip(r_kw["persen_30"], r_kw["label_30"], r_kw["ikon_30"])],
        "Listing dipakai": [f"{n}" if n >= MIN_N else f"{n} (sedikit)" for n in r_kw["n"]],
    })
    if ada_banding:
        st.dataframe(tabel.style.map(warna_label, subset=["Perubahan 7 hari", "Perubahan 30 hari"]),
                     hide_index=True, width="stretch")
    else:  # belum ada riwayat: kolom 7/30 hari akan kosong semua, jadi disembunyikan
        st.dataframe(tabel[["Platform", "Hari ini", "Listing dipakai"]], hide_index=True, width="stretch")
        st.caption("Kolom perbandingan 7 dan 30 hari akan muncul sendiri setelah datanya cukup.")
    st.caption(f"Hanya harga USD; tarif per jam dan anggaran lowongan klien tidak dihitung. "
               f"Perbandingan butuh minimal {MIN_N} listing berharga di kedua hari.")

    if "pesaing" in r_kw and r_kw["pesaing"].notna().any():
        st.markdown("**Jumlah jasa serupa (pesaing)**")
        p = r_kw[r_kw["pesaing"].notna()]
        tabel_p = pd.DataFrame({
            "Platform": [NAMA[x] for x in p["platform"]], "Hari ini": [f"{v:,.0f}" for v in p["pesaing"]],
            "7 hari lalu": ["–" if pd.isna(v) else f"{v:,.0f}" for v in p["pesaing_dulu_7"]],
            "30 hari lalu": ["–" if pd.isna(v) else f"{v:,.0f}" for v in p["pesaing_dulu_30"]],
            "Perubahan 7 hari": [teks_perubahan(a, b, c) for a, b, c in zip(p["pesaing_persen_7"], p["pesaing_label_7"], p["pesaing_ikon_7"])],
            "Sumber": p["pesaing_url"],
        })
        if not p["pesaing_persen_7"].notna().any() and not p["pesaing_dulu_7"].notna().any():
            tabel_p = tabel_p[["Platform", "Hari ini", "Sumber"]]  # belum ada riwayat: sembunyikan kolom kosong
        st.dataframe(tabel_p, hide_index=True, width="stretch",
                     column_config={"Sumber": st.column_config.LinkColumn(display_text="buka sumber ↗")})
        st.caption("Hanya dibandingkan dengan hari yang memakai link sumber yang sama. Kalau halaman sumbernya berganti, "
                   "hasilnya 'belum bisa dibandingkan' (bukan pasar yang tiba-tiba berubah).")

    bagian = []
    for pl in pilih_plat:
        s = snap[(snap["keyword"] == keyword) & (snap["platform"] == pl)].sort_values("tanggal")
        if s.empty or not isinstance(s["total_layanan_url"].iloc[-1], str):
            continue
        sama = s[(s["total_layanan_url"] == s["total_layanan_url"].iloc[-1]) & s["total_layanan"].notna()]
        bagian.append(pd.DataFrame({"platform": pl, "tanggal": sama["tanggal"], "nilai": sama["total_layanan"], "n": 1}))
    if bagian and max(len(b) for b in bagian) >= 2:
        st.altair_chart(grafik(pd.concat(bagian), "Jumlah jasa serupa", mulai_dari_nol=True), width="stretch")

# ===========================================================================
# TAB 3: Permintaan
# ===========================================================================
with tab_minta:
    st.markdown("### Seberapa banyak dicari, dan keyword apa yang populer?")
    st.caption("Jumlah pencarian tidak bisa diambil bot dari platform mana pun: angkanya hanya dimiliki platform itu sendiri. "
               "Yang bisa dilakukan: kamu mengisi angka dari **Alura, eRank, atau Google Trends** (impor CSV atau form di bawah), "
               "lalu dashboard menyusunnya jadi peringkat. Angka dari sumber berbeda memakai skala berbeda, jadi "
               "peringkat dibuat **per sumber** dan tidak pernah dicampur.")

    try:
        manual = muat_permintaan()
    except db.DbError as e:
        st.error(f"Tidak bisa membaca data permintaan: {e}")
        manual = pd.DataFrame(columns=["id", "tanggal", "keyword", "platform", "nilai", "satuan", "sumber", "catatan"])
    if "pesan_simpan" in st.session_state:
        st.success(st.session_state.pop("pesan_simpan"))

    # ---- Cek keyword: user mengetik, dashboard bertanya langsung ke API Etsy
    st.markdown("#### Cek keyword di Etsy: populer atau tidak?")
    st.caption("Ketik keyword lalu klik Cari. Dashboard bertanya langsung ke API resmi Etsy, lalu membandingkannya dengan "
               "keyword yang dipantau bot.")
    with st.form("form_cek_etsy"):
        kolom_k, kolom_b = st.columns([5, 1], vertical_alignment="bottom")
        kata = kolom_k.text_input("Keyword", placeholder="mis. vtuber model, 3d design, pngtuber", max_chars=80)
        cari_klik = kolom_b.form_submit_button("Cari", type="primary", width="stretch")
    if cari_klik:
        st.session_state["kata_etsy"] = " ".join(kata.lower().split())
    kata_cari = st.session_state.get("kata_etsy", "")
    if cari_klik and not kata_cari:
        st.warning("Ketik keyword dulu.")
    elif kata_cari:
        jml = peng["etsy"]["jumlah_listing"]
        try:
            hasil_e = cek_etsy(kata_cari, jml)
            pemb = pembanding_etsy(tuple(peng["keywords"]), jml)
        except (etsy_client.EtsyError, requests.RequestException) as e:
            hasil_e = None
            st.error(f"Etsy tidak bisa dihubungi atau menolak permintaan: {str(e).splitlines()[0]}")
        if hasil_e is not None:
            daftar_e = hasil_e["daftar"]
            skor = hitung.views_per_hari(daftar_e, hasil_e["waktu"])
            pemb_lain = {k: v for k, v in pemb.items() if k != kata_cari}
            label_e, ikon_e, bawah = hitung.label_populer(skor, list(pemb_lain.values()))
            if not daftar_e:
                st.warning(f"Tidak ada listing Etsy untuk **{kata_cari}**. Coba kata yang lebih umum atau ejaan lain.")
            else:
                pesan = (f"{ikon_e} **{kata_cari}: {label_e}**"
                         + ("" if bawah is None else f". Views per hari-nya lebih tinggi dari {round(bawah * len(pemb_lain))} "
                                                      f"dari {len(pemb_lain)} keyword pembanding."))
                {"populer": st.success, "sedang": st.info, "kurang populer": st.warning}.get(label_e, st.info)(
                    pesan if bawah is not None else
                    f"{ikon_e} **{kata_cari}: data kurang.** Terlalu sedikit listing yang cukup lama (min. 30 hari) untuk dinilai.")
                harga_usd = [x["harga"] for x in daftar_e if x["mata_uang"] == "USD" and x["harga"] is not None]
                fav = [x["favorit"] for x in daftar_e if x["favorit"] is not None]
                m1, m2, m3, m4 = st.columns(4)
                m1.metric("Views per hari (tengah)", "–" if skor is None else f"{skor:,.1f}",
                          help="Berapa kali listing dibuka per hari sejak dibuat, nilai tengah dari listing teratas yang umurnya minimal 30 hari.")
                m2.metric("Favorit per listing (tengah)", f"{pd.Series(fav).median():,.0f}" if fav else "–")
                m3.metric("Listing bersaing di Etsy", f"{hasil_e['total']:,}" if hasil_e["total"] is not None else "–",
                          help="Total listing aktif yang cocok dengan kata ini di seluruh Etsy.")
                m4.metric("Harga tengah (USD)", f"{pd.Series(harga_usd).median():,.2f}" if harga_usd else "–")

                grafik_df = pd.DataFrame(
                    [{"keyword": k, "nilai": v, "jenis": "Pembanding"} for k, v in pemb_lain.items() if v is not None]
                    + ([{"keyword": kata_cari, "nilai": skor, "jenis": "Yang kamu cari"}] if skor is not None else []))
                if not grafik_df.empty:
                    urut_g = list(grafik_df.sort_values("nilai", ascending=False)["keyword"])
                    dasar_g = alt.Chart(grafik_df).encode(
                        y=alt.Y("keyword:N", sort=urut_g, title=None, axis=alt.Axis(labelLimit=260, labelFontSize=13)),
                        x=alt.X("nilai:Q", title="Views per hari (tengah)", scale=alt.Scale(zero=True)),
                        color=alt.Color("jenis:N", scale=alt.Scale(domain=["Yang kamu cari", "Pembanding"], range=[SERI[0], C["netral"]]),
                                        legend=alt.Legend(title=None, orient="top")))
                    st.altair_chart(alt.layer(
                        dasar_g.mark_bar(cornerRadiusEnd=4, size=20),
                        dasar_g.mark_text(align="left", dx=8, fontSize=13).encode(text=alt.Text("nilai:Q", format=",.1f"),
                                                                               color=alt.value(C["netral"]))
                    ).properties(height=max(120, 34 * len(grafik_df)), padding={"right": 60}), width="stretch")
                st.caption(f"Sumber: **API resmi Etsy**, {len(daftar_e)} listing teratas (urutan relevansi Etsy), data nyata saat kamu menekan Cari. "
                           "Aturan: populer = lebih tinggi dari minimal 2/3 keyword pembanding, sedang = 1/3 sampai 2/3, kurang populer = di bawahnya. "
                           "Pembandingnya hanya keyword pantauan bot (niche VTuber dan ilustrasi), bukan seluruh Etsy, dan ini minat pada listing, bukan jumlah pencarian.")
                with st.expander("Lihat listing yang dinilai (dengan link sumber)"):
                    st.dataframe(pd.DataFrame(daftar_e)[["judul", "harga", "mata_uang", "views", "favorit", "url"]],
                                 hide_index=True, width="stretch",
                                 column_config={"judul": "Listing", "harga": st.column_config.NumberColumn("Harga", format="%.2f"),
                                                "mata_uang": "Mata uang", "views": st.column_config.NumberColumn("Views", format="%d"),
                                                "favorit": st.column_config.NumberColumn("Favorit", format="%d"),
                                                "url": st.column_config.LinkColumn("Sumber", display_text="buka di Etsy")})

    # ---- Minat pembeli di Etsy: data nyata dari API resmi Etsy, otomatis tiap hari
    st.markdown("#### Keyword yang dipantau bot (Etsy, data harian)")
    try:
        etsy = muat_etsy()
    except db.DbError as e:
        st.error(f"Tidak bisa membaca data Etsy: {e}")
        etsy = pd.DataFrame()
    if etsy.empty:
        st.info("Belum ada data dari API Etsy. Bot harian mengisinya tiap pagi; setelah ~7 hari, kenaikan views dan favorit muncul di sini.")
    else:
        re_ = hitung.ringkasan_etsy(etsy, tren)
        st.caption(f"Sumber: **API resmi Etsy**, {int(re_['n_listing'].max())} listing teratas per keyword (urutan relevansi Etsy), "
                   f"data per {tgl(re_['tanggal'].max())}. **Views** = berapa kali listing dibuka, **favorit** = berapa orang menyukainya. "
                   "Keduanya dihitung sejak listing dibuat, jadi yang dilihat adalah **tambahan 7 hari terakhir** untuk listing yang sama. "
                   "Ini minat pembeli di listing, bukan jumlah pencarian. Bagian ini selalu memakai data nyata, tidak terpengaruh tombol data contoh.")
        if re_["views_7"].notna().any():
            tampil = re_[re_["views_7"].notna()].sort_values("views_7", ascending=False)
            teks = [f"{v:,.0f}" for v in tampil["views_7"]]
            tampil = tampil.assign(teks=teks)
            dasar = alt.Chart(tampil).encode(
                y=alt.Y("keyword:N", sort=list(tampil["keyword"]), title=None, axis=alt.Axis(labelLimit=260, labelFontSize=13)),
                x=alt.X("views_7:Q", title="Views baru dalam ~7 hari", scale=alt.Scale(zero=True)))
            st.altair_chart(alt.layer(dasar.mark_bar(cornerRadiusEnd=4, size=20, color=SERI[0]),
                                      dasar.mark_text(align="left", dx=8, fontSize=13).encode(text="teks:N", color=alt.value(C["netral"])))
                            .properties(height=max(120, 34 * len(tampil)), padding={"right": 90}), width="stretch")
        else:
            st.info("Kenaikan 7 hari belum bisa dihitung: butuh data dari sekitar 7 hari lalu. Hari ini yang tampil hanya kondisi sekarang (tabel di bawah).")

        def _n(v, h):
            return "data kurang" if pd.isna(v) else f"{v:+,.0f}" if h == "f" else f"{v:,.0f}"
        tabel = pd.DataFrame({
            "Keyword": re_["keyword"],
            "Views baru 7 hari": [_n(v, "v") for v in re_["views_7"]],
            "Favorit baru 7 hari": [_n(v, "f") for v in re_["favorit_7"]],
            "Views baru 30 hari": [_n(v, "v") for v in re_["views_30"]],
            "Total views (listing teratas)": re_["views_total"],
            "Total favorit": re_["favorit_total"],
            "_u": re_["views_7"].fillna(-1)}).sort_values("_u", ascending=False).drop(columns="_u")
        st.dataframe(tabel, hide_index=True, width="stretch", column_config={
            "Total views (listing teratas)": st.column_config.NumberColumn(format="%d"),
            "Total favorit": st.column_config.NumberColumn(format="%d")})
        with st.expander("Lihat listing yang dipantau (dengan link sumber)"):
            kw_etsy = st.selectbox("Keyword", sorted(etsy["keyword"].unique()), key="kw_etsy")
            e1 = etsy[(etsy["keyword"] == kw_etsy) & (etsy["tanggal"] == etsy[etsy["keyword"] == kw_etsy]["tanggal"].max())]
            st.dataframe(e1.sort_values("views", ascending=False)[["judul", "harga", "mata_uang", "views", "favorit", "url"]],
                         hide_index=True, width="stretch",
                         column_config={"judul": "Listing", "harga": st.column_config.NumberColumn("Harga", format="%.2f"),
                                        "mata_uang": "Mata uang", "views": st.column_config.NumberColumn("Views", format="%d"),
                                        "favorit": st.column_config.NumberColumn("Favorit", format="%d"),
                                        "url": st.column_config.LinkColumn("Sumber", display_text="buka di Etsy")})

    st.markdown("#### Keyword paling banyak dicari")
    grup = manual.groupby(["sumber", "platform", "satuan"])["keyword"].nunique() if not manual.empty else pd.Series(dtype=int)
    if grup.empty:
        st.info("Belum ada angka. Impor CSV dari Alura atau eRank di bawah, atau isi lewat form. "
                "Setelah ada data, peringkat keyword muncul di sini.")
    else:
        pilihan_grup = {f"{s_} · {NAMA.get(p_, p_)} · {u_} ({n_} keyword)": (s_, p_, u_) for (s_, p_, u_), n_ in grup.items()}
        pilih_grup = st.selectbox("Sumber data", list(pilihan_grup))
        g_sumber, g_plat, g_satuan = pilihan_grup[pilih_grup]
        pr = hitung.peringkat_permintaan(manual, g_sumber, g_plat, g_satuan, top=15)
        dipantau = set(peng["keywords"] + peng.get("keywords_cadangan", []))
        pr["status"] = ["Sudah dipantau bot" if k in dipantau else "Ide keyword baru" for k in pr["keyword"]]
        pr["teks"] = [f"{v:,.0f}" + ("" if pd.isna(p_) else f"  ({round(p_):+d}%)") for v, p_ in zip(pr["nilai"], pr["persen"])]
        urut = list(pr["keyword"])
        dasar = alt.Chart(pr).encode(
            y=alt.Y("keyword:N", sort=urut, title=None, axis=alt.Axis(labelLimit=260, labelFontSize=13)),
            x=alt.X("nilai:Q", title=g_satuan, scale=alt.Scale(zero=True)),
            color=alt.Color("status:N", scale=alt.Scale(domain=["Sudah dipantau bot", "Ide keyword baru"],
                                                        range=[SERI[0], C["netral"]]),
                            legend=alt.Legend(title=None, orient="top")))
        teks_bar = dasar.mark_text(align="left", dx=8, fontSize=13).encode(text="teks:N", color=alt.value(C["netral"]))
        st.altair_chart(alt.layer(dasar.mark_bar(cornerRadiusEnd=4, size=20), teks_bar)
                        .properties(height=max(120, 34 * len(pr)), padding={"right": 130}), width="stretch")
        st.caption(f"Angka dari **{g_sumber}**, berupa perkiraan ({g_satuan}), bukan data resmi {NAMA.get(g_plat, g_plat)}. "
                   "Persen dalam kurung = perubahan dari angka sebelumnya dari sumber yang sama. "
                   "Abu-abu = keyword di luar daftar pantauan, bisa jadi ide untuk ditambahkan ke settings.json.")
        with st.expander("Lihat sebagai tabel"):
            st.dataframe(pr[["keyword", "nilai", "tanggal", "sebelumnya", "status"]], hide_index=True, width="stretch",
                         column_config={"keyword": "Keyword", "nilai": st.column_config.NumberColumn(g_satuan, format="%d"),
                                        "tanggal": st.column_config.DateColumn("Tanggal data", format="DD MMM YYYY"),
                                        "sebelumnya": st.column_config.NumberColumn("Angka sebelumnya", format="%d"),
                                        "status": "Status"})

    st.markdown("#### Impor dari file CSV (Alura, eRank, dll)")
    st.caption("Simpan hasil keyword research sebagai CSV, lalu unggah di sini. Format kolom setiap alat bisa berbeda, jadi "
               "kamu memilih sendiri kolom mana yang berisi keyword dan mana yang berisi angka pencarian. "
               "Baris yang angkanya tidak terbaca (misalnya '<10' atau kosong) dilewati, tidak ditebak.")
    berkas = st.file_uploader("File CSV", type=["csv"], key="csv_permintaan")
    if berkas is not None:
        try:
            tabel_csv = pd.read_csv(berkas, sep=None, engine="python", encoding="utf-8-sig")
        except Exception:
            tabel_csv = None
            st.error("File tidak bisa dibaca sebagai CSV. Pastikan formatnya CSV (bukan .xlsx), lalu coba lagi.")
        if tabel_csv is not None and len(tabel_csv.columns) >= 2:
            kolom = [str(k) for k in tabel_csv.columns]
            tabel_csv.columns = kolom

            def tebak(kata):
                return next((i for i, k in enumerate(kolom) if any(w in k.lower() for w in kata)), 0)

            i1, i2 = st.columns(2)
            kol_kw = i1.selectbox("Kolom berisi keyword", kolom, index=tebak(("keyword", "term", "search", "tag")))
            kol_angka = i2.selectbox("Kolom berisi angka pencarian", kolom,
                                     index=tebak(("volume", "monthly", "searches", "avg")) if len(kolom) > 1 else 0)
            j1, j2, j3, j4 = st.columns(4)
            im_sumber = j1.text_input("Sumber (wajib)", value="Alura", key="im_sumber")
            im_satuan = j2.text_input("Satuan (wajib)", value="perkiraan pencarian/bulan", key="im_satuan")
            im_plat = j3.selectbox("Platform", PLATFORM + ["google", "lainnya"], format_func=lambda x: NAMA.get(x, x.capitalize()),
                                   key="im_plat")
            im_tgl = j4.date_input("Tanggal data", value=db.hari_ini(), key="im_tgl")
            baris_csv, dilewati = hitung.baca_csv_permintaan(tabel_csv, kol_kw, kol_angka)
            st.markdown(f"**Pratinjau:** {len(baris_csv)} keyword siap disimpan, {dilewati} baris dilewati (angka tidak terbaca, "
                        "keyword kosong, atau kembar).")
            if baris_csv:
                st.dataframe(pd.DataFrame(baris_csv).head(8).rename(columns={"keyword": "Keyword", "nilai": "Angka"}),
                             hide_index=True, width="stretch")
                if st.button(f"Simpan {len(baris_csv)} keyword", type="primary", key="im_simpan"):
                    try:
                        n_ = db.impor_permintaan(im_tgl, im_plat, im_satuan, im_sumber, baris_csv)
                        st.session_state["pesan_simpan"] = (f"Tersimpan: {n_} keyword dari {im_sumber} "
                                                            f"({NAMA.get(im_plat, im_plat)}, {tgl(pd.Timestamp(im_tgl))}).")
                        st.rerun()
                    except db.DbError as e:
                        st.error(str(e))
        elif tabel_csv is not None:
            st.error("File ini hanya punya satu kolom. Dibutuhkan minimal kolom keyword dan kolom angka.")

    with st.expander("Cara mengisi dari Google Trends"):
        st.markdown("""
Bot tidak bisa mengambil Google Trends otomatis: Google menolak permintaan otomatis, dan
[API resminya masih alpha dengan akses terbatas](https://developers.google.com/search/apis/trends) (perlu mendaftar).
Cara manual:
1. Buka [trends.google.com](https://trends.google.com), bandingkan beberapa keyword (maksimal 5 sekaligus), pilih periode.
2. Catat angka indeks tiap keyword, misalnya rata-rata atau nilai terakhir.
3. Isi lewat form **Angka dari kamu** di bawah: sumber `Google Trends`, satuan `indeks 0-100`, platform `google`.

Indeks Google Trends **relatif** (100 = paling populer dalam perbandingan itu), bukan jumlah orang, dan mewakili
pencarian di Google, bukan di marketplace.
""")

    st.divider()
    st.markdown("#### Angka dari kamu (manual)")
    st.caption("Isi angka permintaan dari sumber yang kamu punya: statistik pencarian toko Etsy-mu, eRank, Alura, Google Trends, "
               "dan sebagainya. **Sumber dan satuan wajib diisi** (angka tanpa asal-usul tidak disimpan). Angka ini bukan "
               "dari bot, dan tidak dicampur dengan data bot. Tersimpan langsung ke database.")
    SEMUA_KEYWORD = peng["keywords"] + peng.get("keywords_cadangan", [])
    with st.form("form_permintaan", clear_on_submit=True):
        k1, k2, k3 = st.columns(3)
        f_tanggal = k1.date_input("Tanggal data", value=db.hari_ini())
        f_keyword = k2.selectbox("Keyword", SEMUA_KEYWORD, index=SEMUA_KEYWORD.index(keyword))
        f_platform = k3.selectbox("Platform", PLATFORM + ["google", "lainnya"], format_func=lambda x: NAMA.get(x, x.capitalize()))
        k4, k5, k6 = st.columns(3)
        f_nilai = k4.number_input("Angka", min_value=0.0, step=1.0, format="%g")
        f_satuan = k5.text_input("Satuan (wajib)", value="pencarian/bulan", help="Contoh: pencarian/bulan, indeks 0-100")
        f_sumber = k6.text_input("Sumber (wajib)", placeholder="mis. Etsy Shop Stats, eRank")
        f_catatan = st.text_input("Catatan (opsional)")
        if st.form_submit_button("Simpan angka", type="primary"):
            try:
                db.tambah_permintaan(f_tanggal, f_keyword, f_platform, f_nilai, f_satuan, f_sumber, f_catatan)
                st.session_state["pesan_simpan"] = f"Tersimpan: {f_keyword} · {f_platform} · {f_nilai:g} {f_satuan} (sumber: {f_sumber})"
                st.rerun()
            except db.DbError as e:
                st.error(str(e))

    m = manual[manual["keyword"] == keyword].copy()
    if m.empty:
        st.info(f"Belum ada angka manual untuk '{keyword}'. Isi lewat form di atas.")
    else:
        st.dataframe(m[["tanggal", "platform", "nilai", "satuan", "sumber", "catatan"]], hide_index=True, width="stretch",
                     column_config={"tanggal": st.column_config.DateColumn("Tanggal", format="DD MMM YYYY"),
                                    "platform": "Platform", "nilai": st.column_config.NumberColumn("Angka", format="%g"),
                                    "satuan": "Satuan", "sumber": "Sumber", "catatan": "Catatan"})
        m["seri"] = m["sumber"] + " · " + m["platform"]
        ubah = []
        for (seri, satuan), g in m.groupby(["seri", "satuan"]):
            g = g.sort_values("tanggal")
            if len(g) >= 2:
                p_ = hitung.persen(float(g["nilai"].iloc[-1]), float(g["nilai"].iloc[-2]))
                lab, ikon = hitung.label_perubahan(p_, tren)
                ubah.append({"Seri": seri, "Satuan": satuan,
                             "Sebelumnya": f"{g['nilai'].iloc[-2]:g} ({tgl(g['tanggal'].iloc[-2], False)})",
                             "Terbaru": f"{g['nilai'].iloc[-1]:g} ({tgl(g['tanggal'].iloc[-1], False)})",
                             "Perubahan": teks_perubahan(p_, lab, ikon)})
        if ubah:
            st.markdown("**Perubahan terakhir** (dua angka terbaru dari sumber yang sama)")
            st.dataframe(pd.DataFrame(ubah).style.map(warna_label, subset=["Perubahan"]), hide_index=True, width="stretch")
        for satuan, g in m.groupby("satuan"):  # satuan berbeda = skala berbeda, jadi satu grafik per satuan
            if (g.groupby("seri").size() >= 2).any():
                st.markdown(f"**Tren ({satuan})**")
                seri_urut = list(g.groupby("seri").size().sort_values(ascending=False).index[:4])
                g = g[g["seri"].isin(seri_urut)]
                dasar = alt.Chart(g).encode(
                    x=alt.X("tanggal:T", title=None, axis=alt.Axis(format="%d %b")),
                    y=alt.Y("nilai:Q", title=satuan, scale=alt.Scale(zero=True)),
                    color=alt.Color("seri:N", scale=alt.Scale(domain=seri_urut, range=SERI[:len(seri_urut)]),
                                    legend=alt.Legend(title=None, orient="top", symbolType="stroke") if len(seri_urut) > 1 else None),
                    tooltip=[alt.Tooltip("seri:N", title="Seri"), alt.Tooltip("tanggal:T", title="Tanggal", format="%d %b %Y"),
                             alt.Tooltip("nilai:Q", title="Angka", format=",.2f")])
                st.altair_chart(alt.layer(dasar.mark_line(strokeWidth=2), dasar.mark_point(filled=True, size=60, opacity=1))
                                .properties(height=280), width="stretch")

    with st.expander("Hapus angka manual yang keliru"):
        if manual.empty:
            st.caption("Belum ada data.")
        else:
            pilihan = {f"#{r.id} · {tgl(r.tanggal)} · {r.keyword} · {r.platform} · {r.nilai:g} {r.satuan} ({r.sumber})": int(r.id)
                       for r in manual.itertuples()}
            dipilih = st.selectbox("Pilih angka", list(pilihan))
            if st.button("Hapus angka ini"):
                db.hapus_permintaan(pilihan[dipilih])
                st.rerun()

    st.divider()
    st.markdown("#### Petunjuk tambahan: angka 'terjual' di VGen")
    st.caption(f"Jumlah terjual itu total sejak produk dibuat, jadi yang dibaca sebagai tren adalah **penjualan baru**: "
               f"selisih terjual untuk produk yang sama di dua hari (minimal {tren['min_produk_cocok']} produk yang sama). "
               "Hanya dari produk yang muncul di hasil pencarian, bukan seluruh pasar.")
    tj = hitung.ringkasan_terjual(snap, lst, tren)
    if not tj.empty:
        tj = tj[tj["platform"].isin(pilih_plat)]
    if tj.empty:
        st.info("Belum ada data terjual untuk platform yang dipilih.")
    else:
        def teks_baru(b, hari, n):
            return "belum bisa dihitung" if pd.isna(b) else f"+{b:,.0f} dalam {int(hari)} hari ({n} produk)"

        urut_kw = {k: i for i, k in enumerate(peng["keywords"])}
        tj = tj.sort_values("keyword", key=lambda s: s.map(urut_kw))
        tabel_tj = pd.DataFrame({
            "Keyword": tj["keyword"],
            "Penjualan baru ±7 hari": [teks_baru(b, h, n) for b, h, n in zip(tj["baru_7"], tj["hari_7"], tj["cocok_7"])],
            "Penjualan baru ±30 hari": [teks_baru(b, h, n) for b, h, n in zip(tj["baru_30"], tj["hari_30"], tj["cocok_30"])],
            "Produk terdata hari ini": tj["n_produk"],
            "Sudah terjual (total semua produk)": tj["total_terjual"],
        })
        if tj["baru_7"].isna().all() and tj["baru_30"].isna().all():  # kolom kosong semua: sembunyikan
            tabel_tj = tabel_tj.drop(columns=["Penjualan baru ±7 hari", "Penjualan baru ±30 hari"])
        st.dataframe(tabel_tj, hide_index=True, width="stretch",
            column_config={"Sudah terjual (total semua produk)": st.column_config.NumberColumn(
                format="%d", help="Total sejak produk dibuat, BUKAN tren: bisa berubah hanya karena produk yang terbaca berbeda.")})
        if tj["baru_7"].isna().all() and tj["baru_30"].isna().all():
            st.caption("Penjualan baru belum bisa dihitung karena belum ada produk yang sama terlihat di dua hari. "
                       "Sementara itu, lihat produk terlaris saat ini di bawah.")

        harian = [hitung.penjualan_harian(snap, lst, keyword, pl, tren).assign(platform=pl) for pl in pilih_plat]
        harian = [h for h in harian if not h.empty]
        if harian:
            st.markdown(f"**Penjualan baru per hari: {keyword}**")
            st.altair_chart(grafik(pd.concat(harian), "Penjualan baru per hari", mulai_dari_nol=True), width="stretch")

        p = hitung.produk_terjual(snap, lst)
        p = p[(p["keyword"] == keyword) & p["platform"].isin(pilih_plat)]
        if not p.empty:
            p = p[p["tanggal"] == p.groupby("platform")["tanggal"].transform("max")].sort_values("terjual", ascending=False)
            st.markdown(f"**Produk paling banyak terjual: {keyword}**")
            p = p.assign(platform=p["platform"].map(NAMA))
            st.dataframe(p[["platform", "judul", "terjual", "harga", "mata_uang", "rating", "sumber_url"]].head(10),
                         hide_index=True, width="stretch",
                         column_config={"platform": "Platform", "judul": "Judul",
                                        "terjual": st.column_config.NumberColumn("Sudah terjual (total)", format="%d"),
                                        "harga": st.column_config.NumberColumn("Harga", format="%.2f"),
                                        "mata_uang": "Mata uang", "rating": "Rating",
                                        "sumber_url": st.column_config.LinkColumn("Sumber", display_text="buka ↗")})

# ===========================================================================
# TAB 4: Listing dan sumber
# ===========================================================================
with tab_listing:
    st.markdown("### Listing terbaru dan sumbernya")
    st.caption("Setiap baris punya link sumber dan teks aslinya, supaya setiap angka bisa dicek. Label **data nyata** = angkanya "
               "tertulis di sumber dan lolos pemeriksaan kode; **perkiraan** = tanpa angka bersumber.")
    pl_detail = st.selectbox("Platform", pilih_plat, key="detail", format_func=NAMA.get)
    s = snap[(snap["keyword"] == keyword) & (snap["platform"] == pl_detail)]
    if s.empty:
        st.info(f"Belum ada data untuk '{keyword}' di {NAMA[pl_detail]}.")
    else:
        terbaru = s.loc[s["tanggal"].idxmax()]
        rinci = lst[lst["snapshot_id"] == terbaru["id"]].sort_values("harga", na_position="last").copy()
        rinci["jenis_harga"] = rinci["jenis_harga"].map(JENIS_HARGA)
        st.caption(f"{NAMA[pl_detail]} · {keyword} · data {tgl(terbaru['tanggal'])} · {len(rinci)} listing, urut dari termurah")
        kolom = [k for k in ["judul", "harga", "mata_uang", "jenis_harga", "diskon_persen", "terjual", "rating", "label",
                             "sumber_url", "kutipan"] if k in ("judul", "label", "sumber_url", "kutipan") or rinci[k].notna().any()]
        st.dataframe(
            rinci[kolom],
            hide_index=True, width="stretch",
            column_config={"judul": st.column_config.TextColumn("Judul", width="large"),
                           "harga": st.column_config.NumberColumn("Harga", format="%.2f"),
                           "mata_uang": "Mata uang", "jenis_harga": "Jenis harga",
                           "diskon_persen": st.column_config.NumberColumn("Diskon %", format="%d"),
                           "terjual": st.column_config.NumberColumn("Sudah terjual", format="%d"),
                           "rating": "Rating", "label": "Label",
                           "sumber_url": st.column_config.LinkColumn("Sumber", display_text="buka ↗"),
                           "kutipan": "Teks asli dari sumber"})

    st.divider()
    st.markdown("### Kandidat keyword baru")
    st.caption("Label: perkiraan. Frasa ini disebut populer di sumbernya, tetapi itu bukan bukti sedang naik. Pakai sebagai ide.")
    if nyata["baru"].empty:
        st.info("Belum ada kandidat.")
    else:
        st.dataframe(nyata["baru"], hide_index=True, width="stretch",
                     column_config={"tanggal": "Tanggal", "niche": "Niche", "keyword": "Keyword",
                                    "sumber_url": st.column_config.LinkColumn("Sumber", display_text="buka ↗"),
                                    "kutipan": "Teks asli dari sumber"})

# ===========================================================================
# TAB 5: Sistem
# ===========================================================================
with tab_sistem:
    st.markdown("### Pemakaian dan error")
    s1, s2 = st.columns(2)
    s1.metric("Kredit Tavily hari ini", f"{nyata['kredit_hari']} dari {peng['max_searches_per_day']}")
    s2.metric("Kredit Tavily bulan ini", f"{nyata['kredit_bulan']} dari {peng['batas_kredit_bulanan']}")
    st.progress(min(1.0, nyata["kredit_bulan"] / peng["batas_kredit_bulanan"]),
                text="Menurut catatan bot. Angka pasti ada di dashboard Tavily.")
    if nyata["kredit_bulan"] >= peng["peringatan_kredit_bulanan"]:
        st.warning("Kredit bulan ini mendekati batas.")
    if nyata["gagal"].empty:
        st.success("Tidak ada error tercatat.")
    else:
        st.caption("10 error terakhir")
        st.dataframe(nyata["gagal"], hide_index=True, width="stretch")
