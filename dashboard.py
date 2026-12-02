"""
Halaman utama: Keyword Tool untuk Etsy (cek keyword + daftar keyword). Jalankan:  streamlit run dashboard.py
Data langsung dari API resmi Etsy; semua penilaian dihitung hitung.py (kode biasa), bukan AI.
Dashboard lengkap (VGen/Fiverr/Upwork, tren harian, impor CSV) disimpan di dashboard_lengkap.py.
"""
import html
import re
import time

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
gelap = getattr(getattr(st.context, "theme", None), "type", "light") == "dark"
BIRU = "#338ced" if gelap else "#257de0"      # warna Etsy di dashboard lengkap (sudah divalidasi)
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
        kata = kolom_k.text_input("Keyword", placeholder="mis. vtuber model, pngtuber, 3d design",
                                  max_chars=80, label_visibility="collapsed")
        klik = kolom_b.form_submit_button("Jelajahi", type="primary", width="stretch")

if klik:
    st.session_state["kata_etsy"] = " ".join(kata.lower().split())
kata_cari = st.session_state.get("kata_etsy", "")
if klik and not kata_cari:
    st.warning("Ketik keyword dulu, lalu klik Jelajahi.")

try:
    siapkan_db()
    db_ok, semua_daftar = True, db.daftar_semua()
except db.DbError as e:
    db_ok, semua_daftar = False, []
    galat_db = str(e).splitlines()[0]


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

    judul_kol, tombol_kol = st.columns([5, 2], vertical_alignment="center")
    judul_kol.markdown(f'<div class="kw-judul">{html.escape(kata)}</div>', unsafe_allow_html=True)
    with tombol_kol.popover("Simpan ke daftar", icon=":material/bookmark_add:", disabled=not db_ok, width="stretch"):
        BARU = -1
        pilihan = {d["id"]: d["nama"] for d in semua_daftar}
        if len(semua_daftar) < MAKS_DAFTAR_LIST:
            pilihan[BARU] = "+ Daftar baru ..."
        id_daftar = st.selectbox("Simpan ke", list(pilihan), format_func=pilihan.get, key="pilih_daftar_simpan")
        nama_baru = st.text_input("Nama daftar baru", max_chars=60, key="nama_daftar_simpan") if id_daftar == BARU else None
        if st.button("Simpan", type="primary", key="simpan_kw", width="stretch"):
            try:
                if id_daftar == BARU:
                    id_daftar = db.buat_daftar(nama_baru, MAKS_DAFTAR_LIST)
                db.simpan_keyword(id_daftar, kata, MAKS_DAFTAR)
                db.simpan_ringkasan(kata, r)
                st.session_state["pesan_simpan"] = f"'{kata}' disimpan. Lihat di tab Keyword List."
                st.rerun()
            except db.DbError as e:
                st.error(str(e).splitlines()[0])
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


tab_hasil, tab_daftar = st.tabs(["Hasil pencarian", f"Keyword List ({len(semua_daftar)})"])
with tab_hasil:
    if kata_cari:
        st.markdown('<div class="hasil"></div>', unsafe_allow_html=True)
        tampil_hasil(kata_cari)
    else:
        st.caption("Ketik keyword di kotak atas lalu klik Jelajahi.")
with tab_daftar:
    tampil_daftar()
