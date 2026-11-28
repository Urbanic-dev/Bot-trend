"""Cek otomatis untuk pemeriksa jawaban Gemini. Jalankan: python test_periksa.py (tanpa kunci, tanpa kredit)."""
from gemini_client import angka_ada_di_teks, periksa

# --- angka_ada_di_teks
assert angka_ada_di_teks(112.32, "sale price usd 112.32 usd 280.80")
assert angka_ada_di_teks(3800, "(3.8k)")
assert angka_ada_di_teks(8496, "8496 services available")
assert angka_ada_di_teks(1800, "starts at 1,800eur")
assert not angka_ada_di_teks(20, "full body $200")      # 20 tidak boleh cocok dengan 200
assert not angka_ada_di_teks(20, "price 20.5")          # ... atau 20.5
assert not angka_ada_di_teks(999, "price $85+")
assert not angka_ada_di_teks(None, "apa saja")

# --- periksa(): data Tavily palsu + jawaban Gemini palsu yang sengaja berisi kebohongan
tavily = {"results": [
    {"url": "https://vgen.co/a", "title": "Item A", "content": "Full Body ($400): Bust-Up ($300). 6677 sold 5.0"},
    {"url": "https://vgen.co/b", "title": "Item B", "content": "Beranda 380,000+ commission services"},
]}
gemini = {
    "total_layanan": {"nilai": 380000, "sumber_url": "https://vgen.co/b", "kutipan": "380,000+ commission services"},
    "listing": [
        {"judul": "ASLI", "harga": 400, "terjual": 6677, "mata_uang": "USD", "jenis_harga": "tetap",
         "sumber_url": "https://vgen.co/a", "kutipan": "Full Body ($400): Bust-Up ($300). 6677 sold"},
        {"judul": "LINK PALSU", "harga": 50, "mata_uang": "USD",
         "sumber_url": "https://vgen.co/karangan", "kutipan": "price $50"},
        {"judul": "KUTIPAN PALSU", "harga": 50, "mata_uang": "USD",
         "sumber_url": "https://vgen.co/a", "kutipan": "price $50 only today"},
        {"judul": "ANGKA TEBAKAN", "harga": 400, "terjual": 9999, "mata_uang": "USD",
         "sumber_url": "https://vgen.co/a", "kutipan": "Full Body ($400): Bust-Up ($300). 6677 sold"},
    ],
    "judul_terlaris": [{"judul": "Palsu", "sumber_url": "https://x.com", "kutipan": "x"}],
    "ringkasan": "Pasar naik 20 persen",
}
bersih, catatan = periksa(gemini, tavily, "vtuber model", "vgen")
l = bersih["listing"]

assert l[0]["harga"] == 400 and l[0]["terjual"] == 6677 and l[0]["label"] == "data nyata"
assert l[1]["harga"] is None and l[1]["sumber_url"] is None and l[1]["label"] == "perkiraan"  # link palsu
assert l[2]["harga"] is None and l[2]["label"] == "perkiraan"                                   # kutipan palsu
assert l[3]["harga"] == 400 and l[3]["terjual"] is None                                         # hanya tebakan dikosongkan
assert bersih["total_layanan"]["nilai"] == 380000 and bersih["total_layanan"]["label"] == "data nyata"
assert bersih["judul_terlaris"] == []
assert bersih["ringkasan"]["teks"] is None and bersih["ringkasan"]["label"] == "perkiraan"      # ada angka -> dibuang
print("Semua pemeriksaan LOLOS.")

# --- jenis_harga dikoreksi oleh kode berdasarkan kutipan
t2 = {"results": [{"url": "https://f.com/a", "title": "", "content": "Package 2 ($600) dan From $30 serta $87.00+ lalu $6.92"}]}
def _jenis(kutip, harga, jenis):
    g = {"listing": [{"judul": "x", "harga": harga, "jenis_harga": jenis, "mata_uang": "USD",
                      "sumber_url": "https://f.com/a", "kutipan": kutip}]}
    return periksa(g, t2, "k", "p")[0]["listing"][0]["jenis_harga"]
assert _jenis("Package 2 ($600)", 600, "mulai_dari") == "tetap"
assert _jenis("From $30", 30, "tetap") == "mulai_dari"
assert _jenis("$87.00+", 87, "tetap") == "mulai_dari"
print("Pengecekan jenis_harga LOLOS.")

# --- keyword baru: hanya yang sumbernya sah dan keyword-nya tertulis di kutipan
from gemini_client import periksa_keyword_baru
t3 = {"results": [{"url": "https://e.com/x", "title": "", "content": "Popular: chibi vtuber model, cute pngtuber bunny."}]}
m3 = {"keyword_baru": [
    {"keyword": "chibi vtuber model", "sumber_url": "https://e.com/x", "kutipan": "Popular: chibi vtuber model,"},  # sah
    {"keyword": "cute pngtuber bunny", "sumber_url": "https://e.com/palsu", "kutipan": "cute pngtuber bunny"},     # link palsu
    {"keyword": "ghost vtuber rig", "sumber_url": "https://e.com/x", "kutipan": "Popular: chibi vtuber model,"},   # tidak ada di kutipan
    {"keyword": "vtuber model", "sumber_url": "https://e.com/x", "kutipan": "chibi vtuber model"},                # sudah dipantau
]}
ok, _ = periksa_keyword_baru(m3, t3, ["vtuber model"])
assert [x["keyword"] for x in ok] == ["chibi vtuber model"], ok
print("Pengecekan keyword baru LOLOS.")
assert _jenis("$6.92", 6.92, None) == "tetap"   # jenis kosong dari Gemini diisi oleh kode
print("Pengecekan jenis_harga kosong LOLOS.")

# --- keyword baru: bentuk tunggal/jamak dianggap sama (dengan yang sudah dipantau, dan antar-kandidat)
t4 = {"results": [{"url": "https://e.com/y", "title": "", "content": "anime art commissions, anime art commission, vtuber models, glass art, chibi emotes"}]}
def _kw(k): return {"keyword": k, "sumber_url": "https://e.com/y", "kutipan": k}
m4 = {"keyword_baru": [_kw("anime art commissions"), _kw("anime art commission"), _kw("vtuber models"),
                       _kw("glass art"), _kw("chibi emotes")]}
ok4, _ = periksa_keyword_baru(m4, t4, ["vtuber model"])
assert [x["keyword"] for x in ok4] == ["anime art commissions", "glass art", "chibi emotes"], ok4  # jamak/tunggal kembar & yang sudah dipantau dibuang
print("Pengecekan tunggal/jamak LOLOS.")
