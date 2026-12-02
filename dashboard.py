"""
Halaman utama: Keyword Tool untuk Etsy (cek keyword + daftar keyword). Jalankan:  streamlit run dashboard.py
Data langsung dari API resmi Etsy; semua penilaian dihitung hitung.py (kode biasa), bukan AI.
Dashboard lengkap (VGen/Fiverr/Upwork, tren harian, impor CSV) disimpan di dashboard_lengkap.py.
"""
import html
import re
import time
from concurrent.futures import ThreadPoolExecutor

import altair as alt
import pandas as pd
import requests
import streamlit as st

import db
import etsy_client
import hitung
import tavily_client

st.set_page_config(page_title="Keyword Tool Etsy", layout="wide")

peng = tavily_client.baca_pengaturan()
JUMLAH = peng["etsy"]["jumlah_listing"]
MAKS_DAFTAR = peng["etsy"]["maks_daftar_keyword"]      # keyword per daftar
MAKS_DAFTAR_LIST = peng["etsy"]["maks_daftar"]          # jumlah daftar
MAKS_PESAING = peng["etsy"]["maks_pesaing"]
KES = peng["etsy"]["kesehatan"]
MAKS_BULK = 10      # keyword per sekali cari
HARI_BARU, MIN_SAMPEL_KATEGORI = 7, 30      # "baru" = produk dibuat <= 7 hari; sampel minimal 30 listing
gelap = getattr(getattr(st.context, "theme", None), "type", "light") == "dark"
BIRU = "#338ced" if gelap else "#257de0"      # warna Etsy di dashboard lengkap (sudah divalidasi)
SERI = (["#338ced", "#e76624", "#00a888", "#d28e05"] if gelap else ["#257de0", "#f47230", "#00b894", "#f2a600"])  # tervalidasi
NETRAL = "#9c9c9c" if gelap else "#666666"
GALAT_ETSY = (etsy_client.EtsyError, requests.RequestException)


@st.cache_resource(show_spinner=False)
def siapkan_db():
    db.buat_tabel()
    return True


@st.cache_data(ttl=600, show_spinner=False)
def cek_etsy(keyword, jumlah):
    """Pencarian langsung ke API Etsy untuk 1 keyword (disimpan 10 menit supaya klik berulang tidak memakai jatah)."""
    total, daftar = etsy_client.cari_keyword(keyword, jumlah)
    return {"total": total, "daftar": daftar, "waktu": time.time()}


@st.cache_data(ttl=3600, show_spinner=False)
def pembanding_etsy(keywords, jumlah):
    """Views/hari tiap keyword pantauan, dihitung dengan cara yang sama persis dengan keyword yang dicari."""
    hasil, sekarang = {}, time.time()
    for kw in keywords:
        try:
            hasil[kw] = hitung.views_per_hari(etsy_client.listing_teratas(kw, jumlah), sekarang)
        except GALAT_ETSY:
            hasil[kw] = None
    return hasil


def aman_md(teks):
    """Nama buatan pengguna tampil apa adanya (garis bawah, bintang, dll tidak jadi format markdown)."""
    return re.sub(r"([\\`*_{}\[\]()#+\-.!~|<>$])", r"\\\1", teks)


def angka(v, desimal=0, awalan=""):
    return "–" if v is None or pd.isna(v) else f"{awalan}{v:,.{desimal}f}"


def baris(label, nilai, bantuan=None, redup=False):
    st.markdown(f'<div class="stat{" redup" if redup else ""}" title="{bantuan or ""}"><span>{label}</span><b>{nilai}</b></div>',
                unsafe_allow_html=True)


# ---------------------------------------------------------------------------
# Gaya: tipografi besar, kotak cari bentuk pil. Warna mengikuti tema (teks diwarisi, permukaan semi-transparan).
# ---------------------------------------------------------------------------
st.markdown("""<style>
@import url('https://fonts.googleapis.com/css2?family=Figtree:wght@400;500;700&display=swap');
.stApp, .stApp *:not([data-testid="stIconMaterial"]):not([class*="material"]) { font-family: 'Figtree', system-ui, -apple-system, 'Segoe UI', sans-serif; }
[data-testid="InputInstructions"] { display: none; }
[data-testid="stHeader"] { background: transparent; }
[data-testid="stToolbar"] { display: none; }
.block-container { max-width: 1180px; padding-top: 7vh; padding-bottom: 4rem; }

.judul { font-size: clamp(2rem, 4.2vw, 3rem); line-height: 1.22; font-weight: 400 !important; letter-spacing: -0.015em;
         margin: 0; padding: 0; text-wrap: balance; }
.judul mark { background: color-mix(in srgb, #f59e0b 38%, transparent); color: inherit; font-weight: 700;
              padding: 0.02em 0.22em; border-radius: 0.14em; }
.catatan { font-size: 0.85rem; opacity: 0.7; margin-top: 2.2rem; max-width: 30rem; }

/* kotak cari = pil */
[data-testid="stForm"] { border: 1px solid rgba(128,128,128,0.40); border-radius: 999px; background: rgba(128,128,128,0.08);
                         padding: 0.55rem 0.55rem 0.55rem 1.6rem; transition: border-color .2s, box-shadow .2s; }
[data-testid="stForm"]:focus-within { border-color: #4f8fe8; box-shadow: 0 0 0 3px rgba(79,143,232,0.28); }
[data-testid="stForm"] [data-testid="stTextInputRootElement"], [data-testid="stForm"] [data-baseweb="input"],
[data-testid="stForm"] [data-baseweb="base-input"] { background: transparent !important; border: none !important; box-shadow: none !important; }
[data-testid="stForm"] input { font-size: 1.1rem; padding-left: 0; }
[data-testid="stForm"] input::placeholder { opacity: 0.6; }
[data-testid="stForm"] [data-testid="stFormSubmitButton"] button { border-radius: 999px; font-weight: 500; min-height: 2.7rem; }
[data-testid="stForm"] ::selection { background: rgba(79,143,232,0.35); }

.hasil { margin-top: 2.5rem; }
.kw-judul { font-size: 1.7rem; font-weight: 700; letter-spacing: -0.01em; margin: 0.4rem 0 0.2rem; }
.kartu-judul { font-weight: 600; font-size: 0.95rem; margin-bottom: 0.4rem; }
.stat { display: flex; justify-content: space-between; align-items: baseline; gap: 1rem; padding: 0.55rem 0;
        border-bottom: 1px solid rgba(128,128,128,0.25); font-variant-numeric: tabular-nums; }
.stat:last-child { border-bottom: none; }
.stat b { font-weight: 600; font-size: 1.05rem; }
.stat.redup { opacity: 0.6; font-size: 0.9rem; } .stat.redup b { font-weight: 400; font-size: 0.9rem; }

/* kartu widget */
[data-testid="stVerticalBlockBorderWrapper"] { border-radius: 18px; border-color: rgba(128,128,128,0.28); background: rgba(128,128,128,0.045); }
.w-judul { font-weight: 600; font-size: 1.02rem; letter-spacing: -0.005em; }
.w-sub { font-size: 0.82rem; opacity: 0.68; margin: 0.1rem 0 0.7rem; max-width: 46ch; }
.w-kosong { font-size: 0.92rem; opacity: 0.75; padding: 1.1rem 0 0.9rem; max-width: 52ch; line-height: 1.5; }
@media (max-width: 760px) {
  .block-container { padding-top: 3vh; } .catatan { margin-top: 1.2rem; }
  /* di HP tombol tetap di dalam pil (Streamlit biasanya menumpuk kolom) */
  [data-testid="stForm"] [data-testid="stHorizontalBlock"] { flex-wrap: nowrap !important; gap: 0.5rem; }
  [data-testid="stForm"] [data-testid="stColumn"] { min-width: 0 !important; }
  [data-testid="stForm"] { padding-left: 1.1rem; }
}
</style>""", unsafe_allow_html=True)

kiri, kanan = st.columns([5, 6], vertical_alignment="center", gap="large")
with kiri:
    st.markdown('<h1 class="judul">Cek keyword yang sedang <mark>ramai</mark> dilihat pembeli di Etsy</h1>'
                '<div class="catatan">Minat pembeli pada listing Etsy, data langsung dari API resmi Etsy.</div>',
                unsafe_allow_html=True)
with kanan:
    with st.form("form_cek_etsy", border=True):
        kolom_k, kolom_b = st.columns([5, 2], vertical_alignment="center")
        kata = kolom_k.text_input("Keyword", placeholder="mis. vtuber model, pngtuber, 3d design (pisahkan dengan koma)",
                                  max_chars=400, label_visibility="collapsed")
        klik = kolom_b.form_submit_button("Jelajahi", type="primary", width="stretch")

if klik:
    st.session_state["kata_etsy"] = " ".join(kata.lower().split())
kata_cari = st.session_state.get("kata_etsy", "")
if klik and not hitung.parse_keywords(kata_cari)[0]:
    st.warning("Ketik keyword dulu, lalu klik Jelajahi.")

try:
    siapkan_db()
    db_ok, semua_daftar = True, db.daftar_semua()
except db.DbError as e:
    db_ok, semua_daftar = False, []
    galat_db = str(e).splitlines()[0]


def popover_simpan(ringkasan, kunci):
    """Popover 'simpan ke daftar' untuk satu atau banyak keyword. ringkasan = {keyword: hasil hitung.ringkas_keyword}."""
    banyak = len(ringkasan) > 1
    with st.popover(f"Simpan {len(ringkasan)} keyword ke daftar" if banyak else "Simpan ke daftar",
                    icon=":material/bookmark_add:", disabled=not db_ok or not ringkasan, width="stretch"):
        BARU = -1
        pilihan = {d["id"]: d["nama"] for d in semua_daftar}
        if len(semua_daftar) < MAKS_DAFTAR_LIST:
            pilihan[BARU] = "+ Daftar baru ..."
        id_daftar = st.selectbox("Simpan ke", list(pilihan), format_func=pilihan.get, key=f"pilih_daftar_{kunci}")
        nama_baru = st.text_input("Nama daftar baru", max_chars=60, key=f"nama_daftar_{kunci}") if id_daftar == BARU else None
        if st.button("Simpan", type="primary", key=f"simpan_{kunci}", width="stretch"):
            try:
                if id_daftar == BARU:
                    id_daftar = db.buat_daftar(nama_baru, MAKS_DAFTAR_LIST)
                with st.spinner("Menyimpan ..."):
                    tersimpan, penuh = db.simpan_banyak(id_daftar, ringkasan, MAKS_DAFTAR)
                pesan = f"{len(tersimpan)} keyword disimpan." if banyak else f"'{tersimpan[0]}' disimpan." if tersimpan else ""
                if penuh:
                    pesan += f" {len(penuh)} tidak muat karena daftar penuh ({MAKS_DAFTAR} keyword): {', '.join(penuh)}."
                st.session_state["pesan_simpan"] = (pesan + " Lihat di tab Keyword List.").strip()
                st.rerun()
            except db.DbError as e:
                st.error(str(e).splitlines()[0])


@st.cache_data(ttl=600, show_spinner=False)
def cek_banyak(keywords, jumlah):
    """Cari beberapa keyword sekaligus (paralel, maks 5 panggilan bersamaan). Galat satu keyword tidak menggagalkan yang lain."""
    def satu(kw):
        try:
            total, daftar = etsy_client.cari_keyword(kw, jumlah)
            return kw, {"total": total, "daftar": daftar}
        except GALAT_ETSY as e:
            return kw, {"galat": str(e).splitlines()[0]}
    with ThreadPoolExecutor(max_workers=5) as pool:
        hasil = dict(pool.map(satu, keywords))
    return {"waktu": time.time(), "hasil": hasil}


def tampil_banyak(kws, dipotong):
    """Tabel perbandingan beberapa keyword; klik satu baris untuk detail lengkapnya."""
    if dipotong:
        st.warning(f"Maksimal {MAKS_BULK} keyword sekali cari. {dipotong} keyword terakhir dilewati.")
    with st.spinner(f"Bertanya ke Etsy untuk {len(kws)} keyword ..."):
        data = cek_banyak(tuple(kws), JUMLAH)
        pemb = pembanding_etsy(tuple(peng["keywords"]), JUMLAH)
    baris, ringkas = [], {}
    for kw in kws:
        h = data["hasil"][kw]
        if "galat" in h:
            baris.append({"Keyword": kw, "Penilaian": "– gagal", "Catatan": h["galat"][:80]})
            continue
        r = hitung.ringkas_keyword(h["total"], h["daftar"], data["waktu"])
        label, ikon, _ = hitung.label_populer(r["views_per_hari"], [v for k, v in pemb.items() if k != kw])
        catatan = ("tidak ada listing, cek ejaan" if r["n"] == 0 else "listing sedikit, cek ejaan" if r["n"] < 10
                   else "sangat sedikit listing: terlalu spesifik atau salah eja?" if (r["total"] or 0) < 500 else "")
        if r["n"]:
            ringkas[kw] = r
        baris.append({"Keyword": kw, "Penilaian": f"{ikon} {label}", "Views/hari": r["views_per_hari"], "Persaingan": r["total"],
                      "Favorit/listing": r["favorit_tengah"], "Harga median (USD)": r["harga_tengah"],
                      "Listing dinilai": r["n"], "Catatan": catatan})
    df = pd.DataFrame(baris)
    for k in ("Views/hari", "Persaingan", "Favorit/listing", "Harga median (USD)"):
        if k in df:
            df[k] = pd.to_numeric(df[k], errors="coerce")
    df = df.sort_values("Views/hari", ascending=False, na_position="last").reset_index(drop=True)

    judul_b, simpan_b, tutup_b = st.columns([4, 2.4, 1.3], vertical_alignment="center")
    judul_b.markdown(f'<div class="kw-judul">{len(kws)} keyword dibandingkan</div>', unsafe_allow_html=True)
    with simpan_b:
        popover_simpan(ringkas, "banyak")
    if tutup_b.button("Tutup", key="tutup_banyak", icon=":material/close:", width="stretch"):
        st.session_state["kata_etsy"] = ""
        st.rerun()
    if "pesan_simpan" in st.session_state:
        st.success(st.session_state.pop("pesan_simpan"))

    pilih = st.dataframe(df, hide_index=True, width="stretch", on_select="rerun", selection_mode="single-row", key="tabel_banyak",
                         column_config={"Views/hari": st.column_config.NumberColumn(format="%.1f", help="Views per hari (median), diurutkan dari terbesar."),
                                        "Persaingan": st.column_config.NumberColumn(format="%d"),
                                        "Favorit/listing": st.column_config.NumberColumn(format="%d"),
                                        "Harga median (USD)": st.column_config.NumberColumn(format="%.2f"),
                                        "Listing dinilai": st.column_config.NumberColumn(format="%d")})
    st.caption("Klik satu baris untuk melihat detail lengkapnya. Penilaian memakai aturan yang sama untuk semua baris: dibandingkan dengan keyword pantauan "
               "(populer = di atas minimal 2/3 pembanding). Sumber: API resmi Etsy, "
               f"{JUMLAH} listing teratas per keyword. Ini minat pada listing, bukan jumlah pencarian pembeli.")
    if pilih.selection.rows:
        st.divider()
        tampil_hasil(df.iloc[pilih.selection.rows[0]]["Keyword"])


def tampil_hasil(kata):
    try:
        with st.spinner("Bertanya ke Etsy ..."):
            hasil = cek_etsy(kata, JUMLAH)
            pemb = pembanding_etsy(tuple(peng["keywords"]), JUMLAH)
    except GALAT_ETSY as e:
        st.error(f"Etsy tidak bisa dihubungi atau menolak permintaan. {str(e).splitlines()[0]} Coba lagi beberapa menit lagi.")
        return
    daftar = hasil["daftar"]
    if not daftar:
        st.warning(f"Tidak ada listing Etsy untuk **{kata}**. Coba kata yang lebih umum atau ejaan lain.")
        return

    r = hitung.ringkas_keyword(hasil["total"], daftar, hasil["waktu"])
    skor = r["views_per_hari"]
    pemb_lain = {k: v for k, v in pemb.items() if k != kata}
    label, ikon, bawah = hitung.label_populer(skor, list(pemb_lain.values()))

    judul_kol, tombol_kol, tutup_kol = st.columns([4, 2, 1.3], vertical_alignment="center")
    judul_kol.markdown(f'<div class="kw-judul">{html.escape(kata)}</div>', unsafe_allow_html=True)
    if tutup_kol.button("Tutup", key="tutup_hasil", icon=":material/close:", width="stretch"):
        st.session_state["kata_etsy"] = ""
        st.rerun()
    with tombol_kol:
        popover_simpan({kata: r}, "satu")
    pemilik = db.daftar_pemilik(kata) if db_ok else []
    if "pesan_simpan" in st.session_state:
        st.success(st.session_state.pop("pesan_simpan"))
    elif pemilik:
        st.caption(f"Tersimpan di: {', '.join(pemilik)}")

    if bawah is None:
        st.info(f"{ikon} **{kata}: data kurang.** Terlalu sedikit listing yang cukup lama (min. 30 hari) untuk dinilai.")
    else:
        pesan = (f"{ikon} **{kata}: {label}.** Views per hari-nya lebih tinggi dari "
                 f"{round(bawah * len(pemb_lain))} dari {len(pemb_lain)} keyword pembanding.")
        {"populer": st.success, "sedang": st.info, "kurang populer": st.warning}[label](pesan)

    k1, k2, k3 = st.columns([1, 1.25, 1])
    with k1.container(border=True):
        st.markdown('<div class="kartu-judul">Statistik keyword</div>', unsafe_allow_html=True)
        baris("Persaingan (listing di Etsy)", angka(r["total"]), "Total listing aktif yang cocok dengan kata ini di seluruh Etsy.")
        baris("Views per hari (median)", angka(skor, 1), "Median = nilai di tengah kalau diurutkan. Berapa kali listing dibuka per hari sejak dibuat, dari listing teratas berumur minimal 30 hari.")
        baris("Favorit per listing (median)", angka(r["favorit_tengah"]), "Median = nilai di tengah kalau diurutkan.")
        baris("Harga median (USD)", angka(r["harga_tengah"], 2, "$"), "Median = nilai di tengah kalau diurutkan.")
        baris("Pencarian per bulan, klik, CTR", "tidak tersedia", "Etsy tidak membagikan angka ini lewat API resmi.", redup=True)
        baris("Pencari per negara", "tidak tersedia", "Etsy tidak membagikan angka ini lewat API resmi.", redup=True)

    with k2.container(border=True):
        st.markdown('<div class="kartu-judul">Riwayat yang kita catat</div>', unsafe_allow_html=True)
        riw = pd.DataFrame(db.riwayat_ringkasan([kata]), columns=["tanggal", "keyword", "total", "vph", "fav", "harga", "n"]) if db_ok and pemilik else pd.DataFrame()
        if riw.empty or len(riw) < 2:
            st.caption("Simpan keyword ini ke daftar, lalu bot mencatatnya tiap pagi. Grafik tren muncul setelah minimal 2 hari tercatat. "
                       "Etsy tidak menyediakan riwayat, jadi yang tampil hanya yang kita catat sendiri sejak keyword disimpan."
                       + (f" Sudah tercatat {len(riw)} hari." if len(riw) else ""))
        else:
            riw["tanggal"] = pd.to_datetime(riw["tanggal"])
            for kolom, judul in (("total", "Persaingan (listing)"), ("vph", "Views per hari")):
                d = riw.dropna(subset=[kolom]).assign(nilai=lambda x, k=kolom: x[k].astype(float))
                st.altair_chart(alt.Chart(d).mark_line(point=True, color=BIRU, strokeWidth=2.5).encode(
                    x=alt.X("tanggal:T", title=None, axis=alt.Axis(format="%d %b")),
                    y=alt.Y("nilai:Q", title=judul, scale=alt.Scale(zero=False))).properties(height=130), width="stretch")

    with k3.container(border=True):
        st.markdown('<div class="kartu-judul">Kata kunci terkait</div>', unsafe_allow_html=True)
        tg = hitung.tag_terkait(daftar, kata)
        if tg:
            st.dataframe(pd.DataFrame(tg, columns=["Tag", f"Dipakai di (dari {len(daftar)})"]), hide_index=True,
                         width="stretch", height=250)
            st.caption("Tag yang paling sering dipakai listing teratas.")
        else:
            st.caption("Listing teratas tidak memakai tag yang bisa dibaca.")

    gdf = pd.DataFrame([{"keyword": k, "nilai": v, "jenis": "Pembanding"} for k, v in pemb_lain.items() if v is not None]
                       + ([{"keyword": kata, "nilai": skor, "jenis": "Yang kamu cari"}] if skor is not None else []))
    if not gdf.empty:
        st.markdown('<div class="kartu-judul" style="margin-top:1.2rem">Dibandingkan dengan keyword pantauan</div>', unsafe_allow_html=True)
        urut = list(gdf.sort_values("nilai", ascending=False)["keyword"])
        dasar = alt.Chart(gdf).encode(
            y=alt.Y("keyword:N", sort=urut, title=None, axis=alt.Axis(labelLimit=260, labelFontSize=13)),
            x=alt.X("nilai:Q", title="Views per hari (median)", scale=alt.Scale(zero=True)),
            color=alt.Color("jenis:N", scale=alt.Scale(domain=["Yang kamu cari", "Pembanding"], range=[BIRU, NETRAL]),
                            legend=alt.Legend(title=None, orient="top")))
        st.altair_chart(alt.layer(
            dasar.mark_bar(cornerRadiusEnd=4, size=20),
            dasar.mark_text(align="left", dx=8, fontSize=13).encode(text=alt.Text("nilai:Q", format=",.1f"), color=alt.value(NETRAL)),
        ).properties(height=alt.Step(34), padding={"left": 12, "right": 60, "top": 4, "bottom": 4}), width="stretch")

    st.caption(f"Sumber: **API resmi Etsy**, {len(daftar)} listing teratas (urutan relevansi Etsy), data nyata saat kamu menekan Jelajahi. "
               "Aturan penilaian: populer = lebih tinggi dari minimal 2/3 keyword pembanding, sedang = 1/3 sampai 2/3, kurang populer = di bawahnya. "
               "Pembandingnya hanya keyword pantauan bot (niche VTuber dan ilustrasi), bukan seluruh Etsy. "
               "Ini minat pada listing, bukan jumlah orang yang mengetik keyword itu di pencarian.")
    with st.expander("Lihat listing yang dinilai (dengan link sumber)"):
        st.dataframe(pd.DataFrame(daftar)[["judul", "harga", "mata_uang", "views", "favorit", "url"]],
                     hide_index=True, width="stretch",
                     column_config={"judul": "Listing", "harga": st.column_config.NumberColumn("Harga", format="%.2f"),
                                    "mata_uang": "Mata uang", "views": st.column_config.NumberColumn("Views", format="%d"),
                                    "favorit": st.column_config.NumberColumn("Favorit", format="%d"),
                                    "url": st.column_config.LinkColumn("Sumber", display_text="buka di Etsy")})


def statistik_daftar(keywords):
    """Tabel statistik terbaru + perubahan persaingan untuk sekumpulan keyword, dari riwayat harian yang tercatat."""
    riw = pd.DataFrame(db.riwayat_ringkasan(keywords), columns=["tanggal", "keyword", "total", "vph", "fav", "harga", "n"])
    for k in ("total", "vph", "fav", "harga"):
        riw[k] = pd.to_numeric(riw[k].map(lambda v: None if v is None else float(v)), errors="coerce")
    riw["tanggal"] = pd.to_datetime(riw["tanggal"])
    hasil = {}
    for kw in keywords:
        g = riw[riw["keyword"] == kw].sort_values("tanggal")
        if g.empty:
            hasil[kw] = {"Persaingan": None, "Views/hari": None, "Favorit/listing": None, "Harga median (USD)": None,
                         "Perubahan persaingan": "belum ada data", "Data per": None}
            continue
        akhir = g.iloc[-1]
        p = hitung.persen(akhir["total"], g.iloc[-2]["total"]) if len(g) > 1 else None
        hasil[kw] = {"Persaingan": akhir["total"], "Views/hari": akhir["vph"], "Favorit/listing": akhir["fav"],
                     "Harga median (USD)": akhir["harga"],
                     "Perubahan persaingan": "data kurang" if p is None or pd.isna(p) else f"{p:+.1f}%",
                     "Data per": akhir["tanggal"]}
    return hasil


def tampil_daftar():
    if not db_ok:
        st.error(f"Keyword List butuh database, tapi tidak bisa dibuka: {galat_db}")
        return
    if "pesan_daftar" in st.session_state:
        jenis, teks = st.session_state.pop("pesan_daftar")
        getattr(st, jenis)(teks)

    kiri_d, kanan_d = st.columns([1, 3.2], gap="large")
    with kiri_d:
        st.markdown('<div class="kartu-judul">Daftar</div>', unsafe_allow_html=True)
        ids = [d["id"] for d in semua_daftar]
        if "aktif_berikut" in st.session_state:                      # daftar yang baru dibuat langsung terpilih
            st.session_state["daftar_aktif"] = st.session_state.pop("aktif_berikut")
        if ids and st.session_state.get("daftar_aktif") not in ids:
            st.session_state["daftar_aktif"] = ids[0]
        nama = {d["id"]: f'{aman_md(d["nama"])} ({d["jumlah"]})' for d in semua_daftar}
        if ids:
            aktif = st.radio("Daftar", ids, format_func=nama.get, key="daftar_aktif", label_visibility="collapsed")
        penuh = len(semua_daftar) >= MAKS_DAFTAR_LIST
        with st.popover("Daftar baru", icon=":material/add:", disabled=penuh, width="stretch"):
            nama_baru = st.text_input("Nama daftar", max_chars=60, key="nama_daftar_baru", placeholder="mis. Produk VTuber")
            if st.button("Buat daftar", type="primary", key="buat_daftar"):
                try:
                    st.session_state["aktif_berikut"] = db.buat_daftar(nama_baru, MAKS_DAFTAR_LIST)
                    st.session_state["pesan_daftar"] = ("success", f"Daftar '{' '.join(nama_baru.split())}' dibuat.")
                    st.rerun()
                except db.DbError as e:
                    st.error(str(e).splitlines()[0])
        st.caption(f"{len(semua_daftar)} dari {MAKS_DAFTAR_LIST} daftar" + (" (penuh)" if penuh else ""))

    with kanan_d:
        if not ids:
            st.info("Belum ada daftar. Buat lewat **Daftar baru**, atau cari keyword lalu klik **Simpan ke daftar**.")
            return
        d = next(x for x in semua_daftar if x["id"] == aktif)
        isi = db.isi_daftar(aktif)
        judul_d, tombol_d = st.columns([4, 2], vertical_alignment="center")
        judul_d.markdown(f'<div class="kw-judul">{html.escape(d["nama"])}</div>', unsafe_allow_html=True)
        with tombol_d.popover("Ubah atau hapus daftar", icon=":material/edit:", width="stretch"):
            nama_ubah = st.text_input("Nama daftar", value=d["nama"], max_chars=60, key=f"nama_{aktif}")
            if st.button("Simpan nama", key=f"simpan_nama_{aktif}"):
                try:
                    db.ubah_daftar(aktif, nama=nama_ubah)
                    st.rerun()
                except db.DbError as e:
                    st.error(str(e).splitlines()[0])
            st.divider()
            yakin = st.checkbox(f"Ya, hapus daftar ini beserta {len(isi)} keyword di dalamnya", key=f"yakin_{aktif}")
            if st.button("Hapus daftar", disabled=not yakin, key=f"hapus_daftar_{aktif}"):
                db.hapus_daftar(aktif)
                st.session_state["pesan_daftar"] = ("success", f"Daftar '{d['nama']}' dihapus.")
                st.rerun()

        st.caption(f"{len(isi)} dari {MAKS_DAFTAR} keyword. Bot memperbarui semua keyword di daftar tiap pagi (06.00 WIB).")
        with st.expander("Catatan daftar" + (" (ada isi)" if d["catatan"] else ""), expanded=bool(d["catatan"])):
            catatan = st.text_area("Catatan", value=d["catatan"] or "", key=f"catatan_daftar_{aktif}", height=110,
                                   max_chars=2000, label_visibility="collapsed",
                                   placeholder="mis. rencana listing, harga target, ide judul ...")
            if st.button("Simpan catatan", key=f"simpan_catatan_{aktif}"):
                db.ubah_daftar(aktif, catatan=catatan)
                st.session_state["pesan_daftar"] = ("success", "Catatan disimpan.")
                st.rerun()

        if not isi:
            st.info("Daftar ini masih kosong. Cari sebuah keyword di atas, lalu klik **Simpan ke daftar** dan pilih daftar ini.")
            return
        keywords = [k for k, _ in isi]
        stat = statistik_daftar(keywords)
        asli = pd.DataFrame([{"Keyword": k, **stat[k], "Catatan": c or ""} for k, c in isi])
        kunci = ["Keyword", "Persaingan", "Views/hari", "Favorit/listing", "Harga median (USD)", "Perubahan persaingan", "Data per"]
        diedit = st.data_editor(asli, hide_index=True, width="stretch", disabled=kunci, key=f"editor_{aktif}",
                                column_order=["Keyword", "Catatan"] + kunci[1:], column_config={
            "Persaingan": st.column_config.NumberColumn(format="%d"), "Views/hari": st.column_config.NumberColumn(format="%.1f"),
            "Favorit/listing": st.column_config.NumberColumn(format="%d"),
            "Harga median (USD)": st.column_config.NumberColumn(format="%.2f"),
            "Data per": st.column_config.DateColumn(format="DD MMM YYYY"),
            "Catatan": st.column_config.TextColumn("Catatan", help="Klik sel untuk mengetik, lalu klik Simpan catatan keyword.", max_chars=2000)})

        a, b, c = st.columns(3)
        if a.button("Simpan catatan keyword", icon=":material/save:", width="stretch", key=f"simpan_ck_{aktif}"):
            ubah = [(k, n) for k, n, o in zip(diedit["Keyword"], diedit["Catatan"], asli["Catatan"]) if (n or "") != (o or "")]
            for k, n in ubah:
                db.catat_keyword(aktif, k, n)
            st.session_state["pesan_daftar"] = ("success", f"{len(ubah)} catatan disimpan." if ubah else "Tidak ada catatan yang berubah.")
            st.rerun()
        if b.button("Perbarui data daftar ini", icon=":material/refresh:", width="stretch", key=f"perbarui_{aktif}"):
            with st.spinner("Mengambil data terbaru dari Etsy ..."):
                gagal = []
                for kw in keywords:
                    try:
                        total, dl = etsy_client.cari_keyword(kw, JUMLAH)
                        db.simpan_ringkasan(kw, hitung.ringkas_keyword(total, dl, time.time()))
                    except GALAT_ETSY + (db.DbError,) as e:
                        gagal.append(f"{kw}: {str(e).splitlines()[0]}")
                    time.sleep(0.3)
            st.session_state["pesan_daftar"] = (("warning", "Sebagian gagal: " + "; ".join(gagal)) if gagal
                                                else ("success", "Data diperbarui."))
            st.rerun()
        with c.popover("Hapus keyword dari daftar", icon=":material/delete:", width="stretch"):
            hapus = st.multiselect("Pilih keyword", keywords, key=f"hapus_kw_{aktif}")
            if st.button("Hapus yang dipilih", disabled=not hapus, key=f"hapus_kw_btn_{aktif}"):
                db.hapus_keyword(aktif, hapus)
                st.rerun()


# ---------------------------------------------------------------------------
# Beranda: kisi widget (semua angka dari API publik Etsy, tanpa login). Widget tanpa data tampil sebagai keadaan kosong.
# ---------------------------------------------------------------------------
@st.cache_data(ttl=600, show_spinner=False)
def listing_toko_cache(shop_id):
    return etsy_client.listing_toko(shop_id)


def muat_toko():
    kolom = ["tanggal", "shop_id", "terjual", "ulasan", "favorit_toko", "listing_aktif", "views_total"]
    riw = pd.DataFrame(db.riwayat_toko(), columns=kolom)
    for k in kolom[2:]:
        riw[k] = pd.to_numeric(riw[k].map(lambda v: None if v is None else float(v)), errors="coerce")
    riw["tanggal"] = pd.to_datetime(riw["tanggal"])
    return db.toko_semua(), riw


def pantau_toko(nama, peran):
    """Cari toko di Etsy, pantau, dan catat angka hari ini segera (supaya widget langsung punya data). Pesan hasil ke session."""
    pesan = ("warning", "Ketik nama toko dulu.")
    if nama.strip():
        try:
            with st.spinner("Mencari toko di Etsy ..."):
                t = etsy_client.cari_toko(nama)
                if t is None:
                    pesan = ("error", f"Toko '{nama.strip()}' tidak ditemukan. Tulis nama toko persis seperti di alamat etsy.com/shop/NAMA.")
                else:
                    db.tambah_toko(t, peran, MAKS_PESAING)
                    r = dict(t)
                    if peran == "saya":
                        lst = etsy_client.listing_toko(t["shop_id"])
                        r["views_total"], r["favorit_listing_total"] = sum(x["views"] or 0 for x in lst), sum(x["favorit"] or 0 for x in lst)
                    db.simpan_toko_harian(t["shop_id"], r)
                    pesan = ("success", f"Toko '{t['nama']}' dipantau." + (" Grafik terisi setelah ada catatan dari minimal 2 hari." if peran == "pesaing" else ""))
        except (db.DbError,) + GALAT_ETSY as e:
            pesan = ("error", str(e).splitlines()[0])
    st.session_state["pesan_widget"] = pesan
    st.rerun()


def judul_widget(judul, sub=None):
    st.markdown(f'<div class="w-judul">{judul}</div>' + (f'<div class="w-sub">{sub}</div>' if sub else ""), unsafe_allow_html=True)


def kosong(teks):
    st.markdown(f'<div class="w-kosong">{teks}</div>', unsafe_allow_html=True)


def garis(df, warna):
    """Grafik garis per toko. df: tanggal, toko, nilai. warna: {toko: hex}."""
    return alt.Chart(df).mark_line(point=alt.OverlayMarkDef(size=45, filled=True), strokeWidth=2.5).encode(
        x=alt.X("tanggal:T", title=None, axis=alt.Axis(format="%d %b", labelFontSize=12)),
        y=alt.Y("nilai:Q", title="Penjualan per hari", scale=alt.Scale(zero=True)),
        color=alt.Color("toko:N", scale=alt.Scale(domain=list(warna), range=list(warna.values())),
                        legend=alt.Legend(title=None, orient="top", columns=2, columnPadding=16, labelLimit=150, symbolType="stroke")),
        tooltip=[alt.Tooltip("toko:N", title="Toko"), alt.Tooltip("tanggal:T", title="Tanggal", format="%d %b %Y"),
                 alt.Tooltip("nilai:Q", title="Terjual per hari", format=",.1f")]).properties(height=310)


def w_pesaing(toko, riw):
    with st.container(border=True):
        judul_widget("Penjualan pesaing", "Penjualan per hari, dihitung dari selisih total terjual yang dicatat bot tiap pagi.")
        pesaing = [t for t in toko if t["peran"] == "pesaing"]
        saya = [t for t in toko if t["peran"] == "saya"]
        label = {t["shop_id"]: (f'{t["nama"]} (toko saya)' if t["peran"] == "saya" else t["nama"]) for t in toko}
        sel = hitung.selisih_harian(riw, "terjual")
        if sel.empty:
            kosong("Belum ada penjualan harian. Bot mencatat total terjual tiap toko pukul 06.00 WIB; "
                   "grafik muncul setelah sebuah toko tercatat di minimal 2 hari." if toko else
                   "Belum ada toko yang dipantau. Tambahkan toko pesaing di bawah untuk melihat penjualan hariannya.")
        else:
            id_saya = {s["shop_id"] for s in saya}
            terbesar = list(sel.sort_values("tanggal").groupby("shop_id").tail(1).sort_values("nilai", ascending=False)["shop_id"])
            tampil = ([i for i in terbesar if i in id_saya] + [i for i in terbesar if i not in id_saya])[:4]   # palet tervalidasi: 4 warna
            warna = {label[i]: SERI[n] for n, i in enumerate(tampil)}
            d = sel[sel["shop_id"].isin(tampil)].assign(toko=lambda x: x["shop_id"].map(label))
            st.altair_chart(garis(d, warna), width="stretch")
            if sel["shop_id"].nunique() > 4:
                st.caption("Grafik menampilkan toko saya dan pesaing dengan penjualan terbesar (maks. 4). Semua pesaing ada di tabel.")
        if toko:
            terakhir_s = hitung.peringkat_penjualan(riw, {t["shop_id"]: t["nama"] for t in toko}).set_index("shop_id")
            akhir = riw.sort_values("tanggal").groupby("shop_id").tail(1).set_index("shop_id")
            tabel = pd.DataFrame([{
                "Toko": label[t["shop_id"]],
                "Total terjual": akhir["terjual"].get(t["shop_id"]),
                "Terjual per hari (terakhir)": terakhir_s["nilai"].get(t["shop_id"]) if t["shop_id"] in terakhir_s.index else None,
                "Ulasan": akhir["ulasan"].get(t["shop_id"]), "Data per": akhir["tanggal"].get(t["shop_id"])} for t in toko])
            for k in ("Total terjual", "Ulasan"):
                tabel[k] = pd.to_numeric(tabel[k], errors="coerce")
            tabel["Terjual per hari (terakhir)"] = [("–" if pd.isna(v) else f"{v:,.1f}") for v in pd.to_numeric(tabel["Terjual per hari (terakhir)"], errors="coerce")]
            st.dataframe(tabel, hide_index=True, width="stretch", column_config={
                "Total terjual": st.column_config.NumberColumn(format="%d", help="Total penjualan sepanjang masa, angka publik toko di Etsy."),
                "Ulasan": st.column_config.NumberColumn(format="%d"), "Data per": st.column_config.DateColumn(format="DD MMM YYYY")})
        c1, c2, c3 = st.columns([3, 1.3, 1.1], vertical_alignment="bottom")
        nama_p = c1.text_input("Nama toko pesaing", key="nama_pesaing", placeholder="Nama toko pesaing, mis. HeartOfUA", label_visibility="collapsed")
        if c2.button("Tambah", key="tambah_pesaing", disabled=len(pesaing) >= MAKS_PESAING,
                     icon=":material/add:", width="stretch"):
            pantau_toko(nama_p, "pesaing")
        with c3.popover("Hapus", icon=":material/delete:", disabled=not toko, width="stretch"):
            pilih = st.multiselect("Berhenti memantau", [t["shop_id"] for t in toko], format_func=label.get, key="hapus_toko_pilih")
            if st.button("Hapus yang dipilih", disabled=not pilih, key="hapus_toko_btn"):
                for i in pilih:
                    db.hapus_toko(i)
                st.rerun()
        st.caption(f"{len(pesaing)} dari {MAKS_PESAING} pesaing. Angka total terjual adalah angka publik di halaman toko Etsy.")


def w_terbanyak(toko, riw):
    with st.container(border=True):
        judul_widget("Penjualan terbanyak kemarin", "Hanya toko yang kamu pantau, bukan seluruh Etsy.")
        pr = hitung.peringkat_penjualan(riw, {t["shop_id"]: t["nama"] for t in toko})
        if pr.empty:
            kosong("Belum ada peringkat. Muncul setelah toko yang dipantau tercatat di minimal 2 hari berurutan.")
            return
        peran = {t["shop_id"]: t["peran"] for t in toko}
        pr = pr.assign(jenis=lambda x: x["shop_id"].map(lambda i: "Toko saya" if peran.get(i) == "saya" else "Pesaing")).head(8)
        pr["teks"] = [f"{v:,.1f}" for v in pr["nilai"]]
        dasar = alt.Chart(pr).encode(
            y=alt.Y("nama:N", sort=list(pr["nama"]), title=None, axis=alt.Axis(labelLimit=170, labelFontSize=13)),
            x=alt.X("nilai:Q", title=None, scale=alt.Scale(zero=True), axis=None),
            color=alt.Color("jenis:N", scale=alt.Scale(domain=["Toko saya", "Pesaing"], range=[BIRU, NETRAL]), legend=None))
        st.altair_chart(alt.layer(dasar.mark_bar(cornerRadiusEnd=4, size=18),
                                  dasar.mark_text(align="left", dx=6, fontSize=13).encode(text="teks:N", color=alt.value(NETRAL)))
                        .properties(height=alt.Step(30), padding={"right": 50}), width="stretch")
        st.caption(f"Terjual per hari pada catatan terakhir ({tgl_pendek(pr['tanggal'].max())}).")


def tgl_pendek(ts):
    return pd.Timestamp(ts).strftime("%d %b %Y")


def w_kesehatan(toko):
    with st.container(border=True):
        judul_widget("Health Check", "Masalah pada listing tokomu yang bisa dibenahi.")
        saya = next((t for t in toko if t["peran"] == "saya"), None)
        if saya is None:
            kosong("Pantau tokomu untuk memeriksa listing-nya. Cukup nama toko, tanpa login: bot hanya membaca halaman toko yang publik.")
            nama_s = st.text_input("Nama tokomu", key="nama_saya", placeholder="Nama toko Etsy-mu", label_visibility="collapsed")
            if st.button("Pantau toko saya", key="pantau_saya", icon=":material/storefront:", width="stretch"):
                pantau_toko(nama_s, "saya")
            return
        try:
            lst = listing_toko_cache(saya["shop_id"])
        except GALAT_ETSY as e:
            st.error(f"Listing toko tidak bisa dibaca: {str(e).splitlines()[0]}")
            return
        kh = hitung.cek_kesehatan(lst, KES["tag_target"], KES["judul_min_karakter"])
        st.caption(f"Toko **{aman_md(saya['nama'])}**: {kh['n_listing']} listing aktif diperiksa, **{kh['listing_bermasalah']}** punya masalah.")
        baris(f"Tag kurang dari {KES['tag_target']}", f"{kh['tag_kurang']} listing")
        baris("Ada tag satu kata", f"{kh['tag_satu_kata']} listing")
        baris(f"Judul kurang dari {KES['judul_min_karakter']} karakter", f"{kh['judul_pendek']} listing")
        if kh["perbaikan"]:
            st.markdown('<div class="w-sub" style="margin-top:.8rem">Perbaiki dulu (masalah terbanyak, lalu views terbesar)</div>', unsafe_allow_html=True)
            for x in kh["perbaikan"][:4]:
                judul = aman_md(html.escape((x["judul"] or "(tanpa judul)").strip()[:70].rstrip()))
                tautan = f" [buka]({x['url']})" if str(x["url"]).startswith("https://www.etsy.com/") else ""
                masalah = "; ".join(x["masalah"])
                st.markdown(f"**{judul}**{tautan}  \n:gray[{masalah}]")
        else:
            st.success("Tidak ada masalah ditemukan pada aturan yang diperiksa.")
        st.caption("Ejaan belum diperiksa. Tag satu kata dihitung bermasalah karena kurang spesifik untuk pencarian.")


def w_daftar(semua):
    with st.container(border=True):
        judul_widget("Keyword List", "Ringkasan daftarmu. Kelola lengkap di tab Keyword List.")
        punya = [d for d in semua if d["jumlah"]]
        if not punya:
            kosong("Belum ada keyword tersimpan. Cari sebuah keyword lalu klik Simpan ke daftar.")
            return
        nama_daftar = {x["id"]: x["nama"] for x in punya}
        id_pilih = punya[0]["id"] if len(punya) == 1 else st.selectbox(
            "Daftar", list(nama_daftar), format_func=nama_daftar.get, key="daftar_ringkas", label_visibility="collapsed")
        d = next(x for x in punya if x["id"] == id_pilih)
        kws = [k for k, _ in db.isi_daftar(d["id"])]
        stat = statistik_daftar(kws)
        tabel = pd.DataFrame([{"Keyword": k, "Persaingan": stat[k]["Persaingan"], "Views/hari": stat[k]["Views/hari"]}
                              for k in kws[:8]])
        st.dataframe(tabel, hide_index=True, width="stretch", column_config={
            "Persaingan": st.column_config.NumberColumn(format="%d"), "Views/hari": st.column_config.NumberColumn(format="%.1f")})
        st.caption(f"{len(kws)} keyword di '{aman_md(d['nama'])}'" + (f", 8 teratas ditampilkan." if len(kws) > 8 else "."))


def w_views(toko, riw):
    with st.container(border=True):
        judul_widget("Tren views listing", "Views baru per hari di semua listing tokomu: 28 hari terakhir vs 28 hari sebelumnya.")
        saya = next((t for t in toko if t["peran"] == "saya"), None)
        if saya is None:
            kosong("Pantau tokomu di widget Health Check untuk mulai mencatat views listing-nya.")
            return
        tv = hitung.tren_views(riw, saya["shop_id"])
        akhir = riw[riw["shop_id"] == saya["shop_id"]].dropna(subset=["views_total"]).sort_values("tanggal")
        if tv["n_sekarang"] == 0:
            hari = len(akhir)
            kosong(f"Belum ada selisih harian ({hari} hari tercatat). Bot mencatat total views tiap pagi; grafik muncul setelah minimal 2 hari."
                   + (f" Total views listing saat ini: <b>{akhir['views_total'].iloc[-1]:,.0f}</b>." if hari else ""))
            return
        a = tv["sekarang"].assign(seri="28 hari terakhir")
        b = tv["sebelum"].assign(seri="28 hari sebelumnya")
        d = pd.concat([a, b])
        st.altair_chart(alt.Chart(d).mark_line(strokeWidth=2.5, point=alt.OverlayMarkDef(size=30, filled=True)).encode(
            x=alt.X("hari_ke:Q", title="Hari ke-", axis=alt.Axis(tickMinStep=7, labelFontSize=12)),
            y=alt.Y("nilai:Q", title="Views baru per hari", scale=alt.Scale(zero=True)),
            color=alt.Color("seri:N", scale=alt.Scale(domain=["28 hari terakhir", "28 hari sebelumnya"], range=[BIRU, NETRAL]),
                            legend=alt.Legend(title=None, orient="top", columns=1)),
            strokeDash=alt.StrokeDash("seri:N", scale=alt.Scale(domain=["28 hari terakhir", "28 hari sebelumnya"], range=[[1, 0], [5, 4]]), legend=None),
            tooltip=[alt.Tooltip("seri:N", title="Periode"), alt.Tooltip("hari_ke:Q", title="Hari ke-"),
                     alt.Tooltip("nilai:Q", title="Views baru/hari", format=",.0f")]).properties(height=270), width="stretch")
        if tv["persen"] is None:
            st.caption(f"Perbandingan butuh minimal 7 hari data di tiap periode (sekarang {tv['n_sekarang']} dan {tv['n_sebelum']} hari). "
                       f"Views baru di periode ini: {tv['total_sekarang']:,.0f}.")
        else:
            label, ikon = hitung.label_perubahan(tv["persen"], peng["tren"])
            st.caption(f"{ikon} {label}: {tv['persen']:+.0f}% ({tv['total_sekarang']:,.0f} views baru vs {tv['total_sebelum']:,.0f}).")


@st.cache_data(ttl=86400, show_spinner=False)
def kategori_cache():
    return etsy_client.kategori_utama()


@st.cache_data(ttl=1800, show_spinner=False)
def terbaru_cache(taxonomy_id):
    total, daftar = etsy_client.listing_terbaru(taxonomy_id)
    sekarang = time.time()
    return {"total": total, "diperiksa": len(daftar), "baru": hitung.filter_baru(daftar, sekarang, HARI_BARU)}


def w_kategori():
    """Tag yang paling sering dipakai listing yang BARU DIBUAT di satu kategori (data nyata, langsung dari API Etsy)."""
    with st.container(border=True):
        judul_widget("Trending di kategori", f"Tag yang paling sering dipakai listing yang dibuat {HARI_BARU} hari terakhir di kategori ini.")
        try:
            kat = kategori_cache()
            nama = {i: n for i, n in kat}
            awal = next((i for i, n in kat if n == "Art & Collectibles"), kat[0][0])      # niche VTuber dan ilustrasi
            pilih = st.selectbox("Kategori", list(nama), index=list(nama).index(awal), format_func=nama.get,
                                 key="kategori_trending", label_visibility="collapsed")
            with st.spinner("Mengambil listing terbaru ..."):
                hasil = terbaru_cache(pilih)
        except GALAT_ETSY as e:
            st.error(f"Kategori tidak bisa dibaca: {str(e).splitlines()[0]}")
            return
        n = len(hasil["baru"])
        if n < MIN_SAMPEL_KATEGORI:
            kosong(f"Data kurang: hanya {n} listing baru ditemukan dari {hasil['diperiksa']} listing yang baru diaktifkan "
                   f"(minimal {MIN_SAMPEL_KATEGORI}). Coba kategori lain atau muat ulang nanti.")
            return
        d = pd.DataFrame(hitung.tag_terkait(hasil["baru"], "", top=10, per_toko=True), columns=["tag", "jumlah"]).assign(teks=lambda x: x["jumlah"].astype(str))
        dasar = alt.Chart(d).encode(
            y=alt.Y("tag:N", sort=list(d["tag"]), title=None, axis=alt.Axis(labelLimit=135, labelFontSize=13)),
            x=alt.X("jumlah:Q", title=None, axis=None, scale=alt.Scale(zero=True)))
        st.altair_chart(alt.layer(dasar.mark_bar(cornerRadiusEnd=4, size=16, color=BIRU),
                                  dasar.mark_text(align="left", dx=6, fontSize=13).encode(text="teks:N", color=alt.value(NETRAL)))
                        .properties(height=alt.Step(28), padding={"left": 10, "right": 30}), width="stretch")
        st.caption(f"Angka = jumlah toko yang memakai tag itu, dari {n} listing yang dibuat {HARI_BARU} hari terakhir "
                   f"(dipilih dari {hasil['diperiksa']} listing yang baru diaktifkan; kategori ini {hasil['total']:,} listing aktif). "
                   "Ini yang dipakai penjual, bukan jumlah pencarian pembeli.")


def beranda():
    if not db_ok:
        st.error(f"Beranda butuh database, tapi tidak bisa dibuka: {galat_db}")
        return
    toko, riw = muat_toko()
    if "pesan_widget" in st.session_state:
        jenis, teks = st.session_state.pop("pesan_widget")
        getattr(st, jenis)(teks)
    atas_a, atas_b = st.columns([2, 1], gap="medium")
    with atas_a:
        w_pesaing(toko, riw)
    with atas_b:
        w_terbanyak(toko, riw)
        w_kategori()
    bawah_a, bawah_b, bawah_c = st.columns(3, gap="medium")
    with bawah_a:
        w_kesehatan(toko)
    with bawah_b:
        w_daftar(semua_daftar)
    with bawah_c:
        w_views(toko, riw)


if kata_cari:
    st.markdown('<div class="hasil"></div>', unsafe_allow_html=True)
    kws, dipotong = hitung.parse_keywords(kata_cari, MAKS_BULK)
    if len(kws) == 1:
        tampil_hasil(kws[0])
    elif kws:
        tampil_banyak(kws, dipotong)

tab_beranda, tab_daftar = st.tabs(["Beranda", f"Keyword List ({len(semua_daftar)})"])
with tab_beranda:
    beranda()
with tab_daftar:
    tampil_daftar()
