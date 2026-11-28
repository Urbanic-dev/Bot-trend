"""
Bagian yang bertugas bicara dengan Tavily. Dipakai oleh semua skrip.
Bot ini TIDAK membuka Etsy/Fiverr/VGen/Upwork dan TIDAK login: kita hanya meminta
Tavily (mesin pencari) mencarikan halaman publik yang relevan.
"""
import json
import os

import requests
from dotenv import load_dotenv

URL_TAVILY = "https://api.tavily.com/search"

PESAN_ERROR = {
    400: "Permintaan ditolak Tavily (400). Periksa isi settings.json dan keyword.",
    401: "Kunci API Tavily salah atau tidak berlaku (401). Periksa TAVILY_API_KEY di file .env.",
    429: "Terlalu banyak permintaan ke Tavily (429). Tunggu beberapa saat lalu coba lagi.",
    432: "Batas kuota kunci/paket Tavily habis (432). Cek dashboard Tavily.",
    433: "Batas pay-as-you-go Tavily habis (433). Naikkan batasnya di dashboard Tavily.",
}


class TavilyError(Exception):
    """Error dengan pesan ramah (bahasa Indonesia). `kode` = kode HTTP kalau ada."""

    def __init__(self, pesan, kode=None):
        super().__init__(pesan)
        self.kode = kode


def baca_pengaturan():
    try:
        with open("settings.json", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        raise TavilyError("File settings.json tidak ada atau rusak. Jalankan skrip dari folder Bot-trend.")


def cari_query(query, domains, pengaturan):
    """Kirim 1 pencarian ke Tavily (1 kredit). `domains` kosong = seluruh internet. Mengembalikan data JSON."""
    load_dotenv()
    kunci = os.getenv("TAVILY_API_KEY", "").strip()
    if not kunci or kunci == "isi_kunci_kamu_di_sini":
        raise TavilyError(
            "Kunci Tavily belum diisi. Salin .env.example jadi .env, lalu isi TAVILY_API_KEY "
            "(kunci dari https://app.tavily.com)."
        )
    isi = {
        "query": query,
        "search_depth": pengaturan.get("tavily_search_depth", "basic"),  # basic = 1 kredit
        "max_results": 10,  # basic tetap 1 kredit walau minta 10 hasil
        "include_usage": True,
    }
    if domains:
        isi["include_domains"] = domains  # batasi hanya ke situs ini

    try:
        r = requests.post(URL_TAVILY, json=isi, headers={"Authorization": f"Bearer {kunci}"}, timeout=30)
    except requests.exceptions.Timeout:
        raise TavilyError("Tavily tidak menjawab dalam 30 detik. Coba lagi nanti.")
    except requests.exceptions.ConnectionError:
        raise TavilyError("Tidak bisa terhubung ke internet. Periksa koneksimu.")
    except requests.exceptions.RequestException:
        raise TavilyError("Permintaan ke Tavily gagal karena masalah jaringan.")

    if r.status_code in PESAN_ERROR:
        raise TavilyError(PESAN_ERROR[r.status_code], kode=r.status_code)
    if r.status_code != 200:
        raise TavilyError(f"Tavily mengembalikan error {r.status_code}. Coba lagi nanti.", kode=r.status_code)
    try:
        return r.json()
    except ValueError:
        raise TavilyError("Jawaban Tavily tidak bisa dibaca.")


def cari(keyword, nama_platform, pengaturan):
    """Cari 1 keyword di 1 platform (query & situs diambil dari settings.json). Mengembalikan (query, data)."""
    if nama_platform not in pengaturan["platforms"]:
        raise TavilyError(f"Platform '{nama_platform}' tidak ada. Pilihan: {', '.join(pengaturan['platforms'])}")
    platform = pengaturan["platforms"][nama_platform]
    query = platform["query"].format(keyword=keyword)
    return query, cari_query(query, platform["domains"], pengaturan)
