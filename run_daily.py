"""
Bot harian: untuk tiap keyword x platform -> cari (Tavily) -> rangkum (Gemini) -> periksa (kode) -> simpan (Neon).
Ditambah 1 pencarian keyword baru. Satu pekerjaan yang gagal TIDAK menghentikan yang lain.

    python run_daily.py              jalankan semua (yang sudah tersimpan hari ini dilewati, tanpa kredit)
    python run_daily.py --batas 4    uji coba: hanya 4 pekerjaan pertama
    python run_daily.py --ulang      paksa ulang walau hari ini sudah tersimpan
"""
import json
import os
import sys
import time

import requests

import db
import etsy_client
import gemini_client
import hitung
import tavily_client
from gemini_client import GeminiError
from tavily_client import TavilyError

sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def peringatan(pesan):
    """Di GitHub Actions, baris '::warning::' tampil sebagai kotak kuning di halaman hasil."""
    print(f"::warning::{pesan}" if os.getenv("GITHUB_ACTIONS") else f"!! PERINGATAN: {pesan}")


def catat(*a, **kw):
    """Catat ke database; kalau database sedang bermasalah, jangan sampai bot ikut mati."""
    try:
        db.catat(*a, **kw)
    except db.DbError as e:
        print(f"   (gagal menulis log: {e})")


def cari_tavily(nama_cache, fungsi_cari, keadaan):
    """
    Jalankan pencarian Tavily, kecuali hasil hari ini sudah ada di folder cache/ (dipakai kalau menjalankan ulang
    setelah Gemini gagal, supaya kredit tidak terbuang). Mengembalikan data Tavily.
    """
    os.makedirs("cache", exist_ok=True)
    jalur = f"cache/{db.hari_ini()}_{nama_cache}.json"
    if os.path.exists(jalur):
        with open(jalur, encoding="utf-8") as f:
            return json.load(f)
    data = fungsi_cari()
    kredit = (data.get("usage") or {}).get("credits", 1)
    keadaan["kredit_hari"] += kredit
    keadaan["kredit_bulan"] += kredit
    with open(jalur, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    return data, kredit


def tanya_gemini_dengan_ulang(fungsi):
    """Kalau Gemini bilang 'terlalu cepat/sibuk' (429/503), tunggu 30 detik lalu coba SEKALI lagi."""
    try:
        return fungsi()
    except GeminiError as e:
        if e.kode in (429, 503):
            print("   Gemini sibuk/kuota; menunggu 30 detik lalu mencoba sekali lagi ...")
            time.sleep(30)
            return fungsi()
        raise


def tavily_dengan_catatan(nama_cache, fungsi_cari, keyword, platform, keadaan):
    """Pencarian Tavily + catat kredit/error ke log."""
    try:
        hasil = cari_tavily(nama_cache, fungsi_cari, keadaan)
    except TavilyError as e:
        catat("tavily", 0, keyword, platform, "gagal", str(e))
        raise
    if isinstance(hasil, tuple):  # pencarian baru (bukan dari cache)
        data, kredit = hasil
        catat("tavily", kredit, keyword, platform, "ok")
        return data
    return hasil


def kerjakan(keyword, platform, peng, keadaan):
    """1 pekerjaan snapshot: cari -> Gemini -> periksa -> simpan."""
    nama = f"{platform}_{''.join(ch if ch.isalnum() else '_' for ch in keyword.lower())}"
    data = tavily_dengan_catatan(
        nama, lambda: tavily_client.cari(keyword, platform, peng)[1], keyword, platform, keadaan)
    if not data.get("results"):
        raise TavilyError("Tavily tidak memberi hasil untuk pencarian ini.")
    try:
        mentah = tanya_gemini_dengan_ulang(lambda: gemini_client.tanya_gemini(keyword, platform, data, peng))
    except GeminiError as e:
        catat("gemini", 0, keyword, platform, "gagal", str(e))
        raise
    bersih, catatan = gemini_client.periksa(mentah, data, keyword, platform)
    db.simpan(bersih)
    catat("gemini", 0, keyword, platform, "ok", f"{len(catatan)} angka dikosongkan" if catatan else None)
    n_ok = sum(1 for x in bersih["listing"] if x["label"] == "data nyata")
    print(f"   tersimpan: {len(bersih['listing'])} listing ({n_ok} data nyata), {len(catatan)} angka dikosongkan")


def kerjakan_keyword_baru(peng, keadaan):
    """1 pencarian tambahan: cari kandidat keyword baru (niche bergilir tiap hari)."""
    kb = peng["keyword_baru"]
    niche = kb["niche"][db.hari_ini().toordinal() % len(kb["niche"])]
    print(f"Keyword baru, niche: {niche}")
    data = tavily_dengan_catatan(
        "keyword_baru", lambda: tavily_client.cari_query(kb["query"].format(niche=niche), kb["domains"], peng),
        "(keyword baru)", "keyword_baru", keadaan)
    if not data.get("results"):
        raise TavilyError("Tavily tidak memberi hasil untuk pencarian keyword baru.")
    dipantau = peng["keywords"] + peng.get("keywords_cadangan", [])
    try:
        daftar, catatan = tanya_gemini_dengan_ulang(
            lambda: gemini_client.cari_keyword_baru(niche, data, dipantau, peng))
    except GeminiError as e:
        catat("gemini", 0, "(keyword baru)", "keyword_baru", "gagal", str(e))
        raise
    db.simpan_keyword_baru(niche, daftar)
    catat("gemini", 0, "(keyword baru)", "keyword_baru", "ok")
    print(f"   {len(daftar)} kandidat tersimpan: {', '.join(x['keyword'] for x in daftar) or '-'}")


def kerjakan_etsy(peng, hasil, gagal):
    """Ambil listing teratas tiap keyword dari API resmi Etsy (tanpa kredit Tavily). Gagal 1 keyword tidak menghentikan yang lain."""
    if not (os.getenv("ETSY_KEYSTRING") and os.getenv("ETSY_SHARED_SECRET")):
        peringatan("Kunci Etsy (ETSY_KEYSTRING / ETSY_SHARED_SECRET) belum diisi: bagian Etsy API dilewati.")
        return
    try:
        tersimpan = db.daftar_keyword()  # keyword dari "Daftar keyword" di dashboard ikut dipantau tiap hari
    except db.DbError:
        tersimpan = []
    for kw in dict.fromkeys(peng["keywords"] + tersimpan):
        print(f"- etsy API | {kw}")
        try:
            total, daftar = etsy_client.cari_keyword(kw, peng["etsy"]["jumlah_listing"])
            if not daftar:
                raise etsy_client.EtsyError("Etsy tidak memberi listing untuk keyword ini.")
            db.simpan_etsy(kw, daftar)
            db.simpan_ringkasan(kw, hitung.ringkas_keyword(total, daftar, time.time()))
            print(f"   tersimpan: {len(daftar)} listing, persaingan {total}")
            hasil["ok"] += 1
        except (etsy_client.EtsyError, requests.RequestException, db.DbError) as e:
            print(f"   GAGAL (dilewati, lanjut ke berikutnya): {str(e).splitlines()[0]}")
            hasil["gagal"] += 1
            gagal.append(f"etsy API | {kw}: {str(e).splitlines()[0]}")
        time.sleep(1)  # Etsy membatasi 10 permintaan/detik; ini jauh di bawahnya


def kerjakan_toko(hasil, gagal):
    """Catat angka publik tiap toko yang dipantau (penjualan total, ulasan, favorit; untuk 'toko saya' juga total views listing)."""
    if not (os.getenv("ETSY_KEYSTRING") and os.getenv("ETSY_SHARED_SECRET")):
        return
    try:
        toko = db.toko_semua()
    except db.DbError:
        return
    for t in toko:
        print(f"- toko {t['peran']} | {t['nama']}")
        try:
            r = etsy_client.ambil_toko(t["shop_id"])
            if t["peran"] == "saya":
                lst = etsy_client.listing_toko(t["shop_id"])
                r["views_total"] = sum(x["views"] or 0 for x in lst)
                r["favorit_listing_total"] = sum(x["favorit"] or 0 for x in lst)
            db.simpan_toko_harian(t["shop_id"], r)
            print(f"   tersimpan: terjual {r['terjual']}, ulasan {r['ulasan']}"
                  + (f", views listing {r['views_total']}" if "views_total" in r else ""))
            hasil["ok"] += 1
        except (etsy_client.EtsyError, requests.RequestException, db.DbError) as e:
            print(f"   GAGAL (dilewati, lanjut ke berikutnya): {str(e).splitlines()[0]}")
            hasil["gagal"] += 1
            gagal.append(f"toko {t['nama']}: {str(e).splitlines()[0]}")
        time.sleep(1)


def main():
    peng = tavily_client.baca_pengaturan()
    batas_uji = int(sys.argv[sys.argv.index("--batas") + 1]) if "--batas" in sys.argv else None
    ulang = "--ulang" in sys.argv

    db.buat_tabel()
    keadaan = {"kredit_hari": db.kredit_tavily(False), "kredit_bulan": db.kredit_tavily(True)}
    print(f"Kredit Tavily tercatat: hari ini {keadaan['kredit_hari']}/{peng['max_searches_per_day']}, "
          f"bulan ini {keadaan['kredit_bulan']}/{peng['batas_kredit_bulanan']}")

    pekerjaan = [(kw, pl) for kw in peng["keywords"] for pl in peng["platform_harian"]]
    pekerjaan.append(None)  # None = pencarian keyword baru
    if batas_uji:
        pekerjaan = pekerjaan[:batas_uji]

    hasil = {"ok": 0, "dilewati": 0, "gagal": 0}
    gagal = []
    if not batas_uji:  # --batas = uji coba Tavily saja
        kerjakan_etsy(peng, hasil, gagal)
        kerjakan_toko(hasil, gagal)
    tavily_habis = False
    for item in pekerjaan:
        nama = "keyword baru" if item is None else f"{item[1]} | {item[0]}"
        if keadaan["kredit_hari"] >= peng["max_searches_per_day"]:
            peringatan("Batas pencarian harian tercapai. Sisa pekerjaan dilewati, dilanjutkan besok.")
            break
        if keadaan["kredit_bulan"] >= peng["batas_kredit_bulanan"]:
            peringatan("Jatah kredit bulan ini habis. Bot berhenti sampai bulan depan.")
            break
        if tavily_habis:
            break
        if item and not ulang and db.sudah_selesai_hari_ini(*item):
            print(f"- {nama}: sudah tersimpan hari ini, dilewati (0 kredit)")
            hasil["dilewati"] += 1
            continue

        print(f"- {nama}")
        try:
            kerjakan_keyword_baru(peng, keadaan) if item is None else kerjakan(*item, peng, keadaan)
            hasil["ok"] += 1
        except (TavilyError, GeminiError, db.DbError) as e:
            print(f"   GAGAL (dilewati, lanjut ke berikutnya): {str(e).splitlines()[0]}")
            hasil["gagal"] += 1
            gagal.append(f"{nama}: {str(e).splitlines()[0]}")
            if isinstance(e, TavilyError) and e.kode in (432, 433):
                peringatan("Kuota Tavily habis. Sisa pekerjaan dilewati, dicoba lagi besok.")
                tavily_habis = True
        time.sleep(peng["jeda_antar_pekerjaan_detik"])  # jeda supaya tidak kena batas "terlalu cepat"

    if keadaan["kredit_bulan"] >= peng["peringatan_kredit_bulanan"]:
        peringatan(f"Kredit Tavily bulan ini sudah {keadaan['kredit_bulan']} dari {peng['batas_kredit_bulanan']}.")

    print(f"\n=== Selesai === berhasil: {hasil['ok']} | dilewati: {hasil['dilewati']} | gagal: {hasil['gagal']}")
    print(f"Kredit Tavily: hari ini {keadaan['kredit_hari']}, bulan ini {keadaan['kredit_bulan']} (menurut catatan bot)")
    for g in gagal:
        print("  gagal ->", g)
    # Exit code 1 hanya kalau TIDAK ADA yang berhasil, supaya GitHub memberi tahu kamu lewat email.
    sys.exit(1 if hasil["gagal"] and not hasil["ok"] and not hasil["dilewati"] else 0)


if __name__ == "__main__":
    try:
        main()
    except (TavilyError, db.DbError) as e:
        sys.exit(f"\nGAGAL TOTAL: {e}")
