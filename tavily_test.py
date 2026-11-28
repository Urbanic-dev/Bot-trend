"""
Tes Tavily: cari 1 keyword di 1 platform dan tampilkan hasilnya (1 kredit).

    python tavily_test.py                      (keyword pertama, platform etsy)
    python tavily_test.py "pngtuber" fiverr    (keyword dan platform pilihan)
"""
import sys

import tavily_client

sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # agar huruf aneh tidak error di Windows

try:
    pengaturan = tavily_client.baca_pengaturan()
    keyword = sys.argv[1] if len(sys.argv) > 1 else pengaturan["keywords"][0]
    platform = sys.argv[2] if len(sys.argv) > 2 else "etsy"
    query, data = tavily_client.cari(keyword, platform, pengaturan)
except tavily_client.TavilyError as e:
    sys.exit(str(e))

print(f"Query yang dipakai: {query}\n")
hasil = data.get("results", [])
if not hasil:
    sys.exit("Tidak ada hasil untuk keyword ini. Coba keyword lain.")

for i, item in enumerate(hasil, start=1):
    print(f"{i}. {item.get('title')}")
    print(f"   URL  : {item.get('url')}")
    print(f"   Skor : {item.get('score')}")
    print(f"   Isi  : {(item.get('content') or '')[:300]}\n")

kredit = (data.get("usage") or {}).get("credits")
if kredit is not None:
    print(f"Kredit Tavily terpakai: {kredit}")
