"""
Tes Gemini: ubah hasil Tavily menjadi JSON rapi, lalu periksa dengan kode.

    python gemini_test.py --models                  (lihat nama model yang boleh dipakai)
    python gemini_test.py "vtuber model" vgen       (keyword + platform)

Hasil Tavily disimpan di folder cache/, jadi menjalankan ulang tidak memakai kredit Tavily lagi.
Hapus file di cache/ kalau kamu mau mencari ulang.
"""
import json
import os
import re
import sys

import db
import gemini_client
import tavily_client

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

try:
    pengaturan = tavily_client.baca_pengaturan()

    if "--models" in sys.argv:
        print("Model yang bisa dipakai kunci ini (salin salah satu ke 'gemini_model' di settings.json):")
        for m in gemini_client.daftar_model():
            print("  ", m)
        sys.exit(0)

    args = [a for a in sys.argv[1:] if not a.startswith("--")]  # abaikan opsi seperti --simpan
    keyword = args[0] if len(args) > 0 else pengaturan["keywords"][0]
    platform = args[1] if len(args) > 1 else "etsy"

    # 1. Ambil hasil Tavily (dari cache kalau sudah pernah dicari)
    os.makedirs("cache", exist_ok=True)
    nama_file = f"cache/tavily_{platform}_{re.sub(r'[^a-z0-9]+', '_', keyword.lower())}.json"
    if os.path.exists(nama_file):
        with open(nama_file, encoding="utf-8") as f:
            data_tavily = json.load(f)
        print(f"[1] Pakai hasil Tavily dari cache: {nama_file} (0 kredit)")
    else:
        _, data_tavily = tavily_client.cari(keyword, platform, pengaturan)
        with open(nama_file, "w", encoding="utf-8") as f:
            json.dump(data_tavily, f, ensure_ascii=False, indent=1)
        print(f"[1] Mencari lewat Tavily (1 kredit), disimpan ke {nama_file}")
    if not data_tavily.get("results"):
        sys.exit("Tavily tidak memberi hasil, tidak ada yang bisa diringkas.")

    # 2. Gemini mengubah teks jadi JSON
    print(f"[2] Mengirim {len(data_tavily['results'])} hasil ke Gemini (model: {pengaturan['gemini_model']}) ...")
    mentah = gemini_client.tanya_gemini(keyword, platform, data_tavily, pengaturan)

    # 3. Kode memeriksa jawaban Gemini
    bersih, catatan = gemini_client.periksa(mentah, data_tavily, keyword, platform)
    # 4. (Tahap 3) Simpan ke database kalau diminta dengan --simpan
    if "--simpan" in sys.argv:
        sid, n = db.simpan(bersih)
        print(f"[4] Tersimpan ke database: snapshot #{sid} dengan {n} listing.")
except (tavily_client.TavilyError, gemini_client.GeminiError, db.DbError) as e:
    sys.exit(f"\nGAGAL: {e}")

print("\n=== Hasil pemeriksaan kode ===")
n_awal = sum(1 for it in (mentah.get("listing") or []) if isinstance(it, dict))
n_nyata = sum(1 for it in bersih["listing"] if it["label"] == "data nyata")
print(f"Listing dari Gemini: {n_awal} | berlabel 'data nyata': {n_nyata} | 'perkiraan': {len(bersih['listing']) - n_nyata}")
print(f"Angka yang dikosongkan karena gagal diperiksa: {len(catatan)}")
for c in catatan:
    print("  -", c)

print("\n=== JSON bersih (yang nanti disimpan ke database) ===")
print(json.dumps(bersih, ensure_ascii=False, indent=2))
