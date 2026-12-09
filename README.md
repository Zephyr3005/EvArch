# EvArch

Aplikasi kompresi file dan folder berbasis GUI, mirip 7-Zip File Manager versi mini. Semua algoritma kompresinya ditulis sendiri dari nol dengan Python.

## Fitur

- Kompres file atau folder (banyak file sekaligus) ke arsip `.kres`
- Ekstrak kembali 100% identik, diverifikasi dengan CRC32
- Algoritma dipilih otomatis per blok data: RLE, Huffman, LZ77, atau LZ77+Huffman
- Menampilkan ukuran asli, ukuran hasil, rasio kompresi (%), dan waktu kompresi
- Jelajahi isi arsip, ekstrak sebagian, dan tes arsip
- Tanpa dependensi, hanya pustaka standar Python

## Instalasi

**Pakai `.exe` (Windows):** unduh `EvArch.exe` dari halaman [Releases](../../releases) lalu jalankan. Python tidak perlu dipasang.

**Dari source:** butuh Python 3.8+ dengan Tkinter.

```bash
git clone https://github.com/<username>/<nama-repo>.git
cd <nama-repo>
python evarch.py
```

## Pemakaian singkat

| Tujuan | Langkah |
|---|---|
| Kompres | Pilih file/folder, klik **Tambah**, tentukan nama arsip, **OK** |
| Ekstrak | Buka file `.kres` (double-click), klik **Ekstrak**, pilih folder tujuan |
| Cek arsip | Buka arsip, klik **Tes** |

Setelah kompresi atau ekstraksi selesai, muncul ringkasan ukuran, rasio, waktu, dan metode yang dipakai.

## Dokumentasi lengkap

Panduan pemakaian lengkap, penjelasan algoritma, format arsip, API modul, keamanan, dan pemecahan masalah ada di [DOKUMENTASI.md](DOKUMENTASI.md).

## Keterbatasan singkat

- Ditulis dengan Python murni, jadi kompresi file sangat besar terasa lambat.
- File yang sudah terkompresi (JPG, MP4, ZIP, dan sejenisnya) hampir tidak mengecil.
- Rasio kompresi masih di bawah 7-Zip dan WinRAR.

Daftar lengkap ada di [DOKUMENTASI.md](DOKUMENTASI.md#12-keterbatasan).