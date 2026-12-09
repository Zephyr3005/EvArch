# EvArch

Aplikasi kompresi file dan folder berbasis GUI, mirip 7-Zip File Manager versi mini. Semua algoritma kompresinya ditulis sendiri dari nol dengan Python, tanpa library kompresi bawaan seperti `zlib.compress`, `gzip`, atau `lzma`.

## Daftar isi

1. [Fitur](#fitur)
2. [Instalasi](#instalasi)
3. [Cara memakai aplikasi](#cara-memakai-aplikasi)
4. [Contoh hasil uji](#contoh-hasil-uji)
5. [Cara kerja](#cara-kerja)
6. [Format arsip](#format-arsip)
7. [Keamanan dan keandalan](#keamanan-dan-keandalan)
8. [Memakai EvArch sebagai modul Python](#memakai-evarch-sebagai-modul-python)
9. [Pengujian](#pengujian)
10. [Keterbatasan](#keterbatasan)
11. [Pemecahan masalah](#pemecahan-masalah)
12. [Rencana pengembangan](#rencana-pengembangan)

## Fitur

- Kompres file atau folder (banyak file sekaligus, termasuk subfolder) ke arsip `.kres`
- Ekstrak kembali **100% identik** dengan aslinya, diverifikasi dengan CRC32 per file
- Metode dipilih **otomatis** per blok data: RLE, Huffman, LZ77, atau LZ77+Huffman
- Menampilkan ukuran asli, ukuran hasil, rasio kompresi (%), waktu, dan metode yang dipakai
- Antarmuka minimalis ala File Manager: menu, toolbar, address bar, daftar file, dan status bar
- Jelajahi isi arsip seperti folder biasa, ekstrak sebagian, dan tes arsip tanpa menulis file
- Tombol Batal, progress bar dengan estimasi sisa waktu
- Tanpa dependensi, satu file Python yang hanya memakai pustaka standar

## Instalasi

### Opsi 1: Pakai `.exe` (Windows)

Unduh `EvArch.exe` dari halaman [Releases](../../releases), lalu jalankan. Python tidak perlu dipasang.

### Opsi 2: Jalankan dari source

Syarat: Python 3.8 atau lebih baru dengan Tkinter. Di Windows, pastikan opsi **tcl/tk and IDLE** dicentang saat memasang Python dari [python.org](https://www.python.org/downloads/).

```bash
git clone https://github.com/Zephyr3005/EvArch.git
cd EvArch
python EvArch.py
```

### Membuat `.exe` sendiri

```bash
pip install pyinstaller
pyinstaller --onefile --windowed --name EvArch EvArch.py
```

Hasilnya ada di folder `dist/`. Opsi `--windowed` menyembunyikan jendela konsol, dan `--onefile` membungkus semuanya jadi satu berkas.

## Cara memakai aplikasi

### Mengenal tampilan

Jendela utama punya lima bagian:

| Bagian | Fungsi |
|---|---|
| Menu | File, Edit, Tampilan, Bantuan |
| Toolbar | Tombol **Tambah**, **Ekstrak**, **Tes**, **Info** |
| Address bar | Menampilkan lokasi saat ini. Bisa diketik lalu Enter. Tombol `↑` naik satu level |
| Daftar file | Isi folder atau isi arsip. Klik judul kolom untuk mengurutkan |
| Status bar | Jumlah objek terpilih, ukuran, dan ringkasan arsip |

Tombol toolbar menyesuaikan konteks. **Tambah** aktif kalau ada file atau folder terpilih di folder biasa. **Ekstrak** dan **Tes** aktif kalau arsip sedang terbuka atau satu arsip terpilih.

### Mengompres file atau folder

1. Jalankan EvArch (`EvArch.exe` atau `python EvArch.py`).
2. Telusuri ke folder yang berisi file yang mau dikompres, lewat daftar file atau dengan mengetik path di address bar.
3. Pilih satu atau banyak item. Pakai `Ctrl`+klik untuk memilih beberapa, `Shift`+klik untuk memilih rentang, atau `Ctrl+A` untuk semuanya.
4. Klik **Tambah** di toolbar, atau klik kanan lalu pilih **Tambah ke arsip…**.
5. Di dialog **Tambah ke Arsip**:
   - Atur nama dan lokasi arsip. Ekstensi default `.kres`. Tombol `…` membuka pemilih lokasi.
   - Kolom **Metode kompresi** hanya informasi: EvArch memilih sendiri yang terbaik, jadi tidak ada yang perlu diatur.
   - Biarkan **Verifikasi hasil (CRC32)** tercentang supaya arsip langsung dicek setelah dibuat.
6. Tekan **OK**. Dialog progres menampilkan waktu berlalu, sisa waktu, kecepatan, ukuran yang sudah diproses, dan rasio sementara.
7. Setelah selesai, jendela hasil muncul. Tombol **Buka lokasi** membuka folder tempat arsip disimpan.

Arti kartu pada jendela hasil kompresi:

| Kartu | Arti |
|---|---|
| Ukuran asli | Total ukuran semua file sebelum dikompres |
| Ukuran hasil | Ukuran file arsip, sudah termasuk header |
| Rasio kompresi | Penghematan ruang: `(1 − hasil / asli) × 100%` |
| Waktu kompresi | Lama proses, beserta metode yang dipakai |

Tabel di bawahnya merinci tiap file: ukuran asli, ukuran hasil, rasio, metode, dan waktu. Rasio **negatif** berarti hasil lebih besar dari aslinya. Itu terjadi pada file yang sangat kecil atau tidak bisa dipadatkan, karena ada tambahan header.

### Mengekstrak arsip

1. Buka arsip dengan salah satu cara:
   - double-click file `.kres` di daftar file,
   - **File → Buka arsip…** (`Ctrl+O`),
   - atau ketik path arsip di address bar lalu Enter.
2. Jelajahi isinya seperti folder biasa. Double-click folder untuk masuk, `Backspace` atau `..` untuk naik.
3. Klik **Ekstrak**.
   - Tanpa item terpilih, **semua** isi arsip diekstrak.
   - Kalau ada item terpilih, hanya item itu (beserta isinya, kalau folder) yang diekstrak.
4. Di dialog **Ekstrak**, pilih folder tujuan. Centang **Timpa file yang sudah ada tanpa bertanya** kalau tidak mau ditanya konfirmasi.
5. Tekan **OK**. Setelah selesai, jendela hasil menampilkan ukuran arsip, ukuran hasil ekstrak, rasio, dan waktu dekompresi. Semua file sudah lolos pengecekan CRC32.

Kalau ada file di tujuan yang namanya sama dan opsi timpa mati, EvArch menanyakan konfirmasi dulu sebelum menimpa.

### Mengecek arsip

- **Tes** membaca seluruh arsip dan mencocokkan CRC32 tiap file tanpa menulis apa pun ke disk. Pakai ini untuk memastikan arsip tidak rusak, misalnya setelah diunduh atau dipindahkan.
- **Info** menampilkan jumlah file, ukuran asli, ukuran arsip, rasio, dan metode yang dipakai.

### Membatalkan proses

Tombol **Batal** di dialog progres menghentikan proses. Pada kompresi, file arsip yang belum selesai otomatis dihapus.

### Pintasan

| Tombol | Fungsi |
|---|---|
| `Ctrl+O` | Buka arsip |
| `Ctrl+A` | Pilih semua |
| `F5` | Segarkan |
| `Backspace` | Naik satu level |
| `Enter` / double-click | Buka folder atau arsip |
| Klik kanan | Menu konteks: Tambah, Ekstrak, Tes, Info |

## Contoh hasil uji

Hasil berikut berasal dari `python EvArch.py --selftest` dan pengukuran tambahan pada data sintetis yang sama, dijalankan di Linux dengan Python 3.13. Waktu di komputermu akan berbeda, tapi ukuran hasil dan rasionya sama persis karena algoritmanya deterministik.

### Kompresi dan dekompresi

Pada semua baris, hasil dekompresi **identik byte-per-byte** dengan file asli.

| File uji | Isi | Ukuran asli | Ukuran hasil | Rasio | Waktu kompresi | Waktu dekompresi |
|---|---|---:|---:|---:|---:|---:|
| `teks.txt` | Kalimat yang diulang | 196.000 B | 811 B | 99,59% | 188 ms | 1 ms |
| `prosa.txt` | Teks acak dari 9 kata | 413.319 B | 62.810 B | 84,80% | 548 ms | 24 ms |
| `nol.bin` | Byte nol semua | 300.000 B | 1.070 B | 99,64% | 188 ms | 2 ms |
| `campuran.bin` | Nol, acak, teks, dan `0xFF` bercampur | 1.301.000 B | 788.334 B | 39,41% | 1.303 ms | 237 ms |
| `acak.bin` | Byte acak | 150.000 B | 150.050 B | −0,03% | 83 ms | 0 ms |
| Folder `proyek` | 7 file, subfolder bersarang, folder kosong, nama unicode | 2.365.320 B | 1.003.444 B | 57,58% | 2,19 s | - |

Beberapa hal yang bisa dibaca dari tabel:

- **Data berpola** (teks berulang, blok nol) menyusut sampai lebih dari 99%.
- **Data acak** tidak bisa dipadatkan. EvArch menyimpannya mentah, jadi ukurannya hanya bertambah 50 byte untuk header. Begitu juga file yang sudah terkompresi seperti JPG, MP4, dan ZIP.
- **Dekompresi jauh lebih cepat** daripada kompresi, karena tidak ada proses pencarian pola.
- Folder `proyek` memakai beberapa metode sekaligus (LZ77+Huffman untuk data berpola, Simpan untuk data acak), dan strukturnya kembali utuh, termasuk folder kosong dan nama file berkarakter unicode.

### Pemilih otomatis melawan metode tunggal

Ukuran hasil (byte) bila satu blok dikompres dengan tiap metode. Angka terkecil dipilih otomatis.

| File uji | Asli | RLE | Huffman | LZ77 | LZ77+Huffman | Dipilih |
|---|---:|---:|---:|---:|---:|---|
| `teks.txt` | 196.000 | 197.532 | 102.628 | 2.421 | **761** | LZ77+Huffman |
| `prosa.txt` | 413.319 | 416.549 | 211.769 | 79.866 | **62.759** | LZ77+Huffman |
| `nol.bin` | 300.000 | 4.616 | 37.628 | 3.623 | **1.021** | LZ77+Huffman |
| `campuran.bin` | 1.048.576 | 982.332 | 984.981 | 825.203 | **787.308** | LZ77+Huffman |
| `acak.bin` | 150.000 | 151.172 | 150.128 | 168.748 | 161.097 | **Simpan (150.000)** |

Angka tersebut adalah ukuran payload satu blok tanpa header arsip, jadi sedikit lebih kecil dari ukuran file arsip pada tabel sebelumnya.

Tidak ada satu metode tunggal yang selalu menang: RLE mengalahkan Huffman pada `nol.bin`, Huffman mengalahkan RLE pada teks, dan untuk data acak semuanya kalah dari menyimpan mentah. Karena itulah EvArch mencoba semuanya.

### Pemeriksaan ketahanan

| Pemeriksaan | Hasil |
|---|---|
| File kosong (0 byte) dan file 1 byte | Kembali identik. Arsip file kosong berukuran 43 byte (header) |
| Folder bersarang, folder kosong, nama unicode | Struktur dan isi kembali identik |
| Banyak sumber dalam satu arsip | Daftar isi benar |
| Ekstrak sebagian | Hanya item yang dipilih yang diekstrak |
| Tes arsip tanpa menulis file | Lulus |
| Deteksi konflik file yang sudah ada | Benar |
| Arsip yang sengaja dirusak satu byte | Terdeteksi lewat CRC32, dan tidak ada file hasil yang tersisa |

## Cara kerja

### Pemilihan metode otomatis

File dipecah menjadi blok 1 MiB. Setiap blok dicoba dengan beberapa metode, lalu yang hasilnya paling kecil disimpan:

| Kode | Metode | Cocok untuk |
|---|---|---|
| 0 | Simpan (mentah) | Data yang tidak bisa dipadatkan |
| 1 | RLE | Byte sama yang berulang panjang, mis. blok nol |
| 2 | Huffman | Distribusi byte tidak merata, mis. teks |
| 3 | LZ77 | Pola atau potongan data yang berulang |
| 4 | LZ77+Huffman | Keluaran LZ77 dipadatkan lagi oleh Huffman |

Karena pilihan dibuat per blok, satu file besar bisa memakai beberapa metode berbeda. Dua mekanisme menjaga hasil dan kecepatan:

1. **Fallback mentah.** Kalau tidak ada metode yang lebih kecil dari data asli, blok disimpan apa adanya, jadi ukuran tidak membengkak selain header.
2. **Uji sampel.** Untuk blok lebih dari 64 KB, EvArch menguji dulu 64 KB pertama dengan LZ77. Kalau penghematannya kurang dari 3%, LZ77 dan LZ77+Huffman dilewati untuk blok itu. Ini mencegah waktu terbuang pada file yang sudah terkompresi.

### RLE (varian PackBits)

- Byte kontrol `< 128`: diikuti `(kontrol + 1)` byte literal (1–128 byte).
- Byte kontrol `>= 128`: byte berikutnya diulang `(kontrol − 128 + 3)` kali (3–130 kali).

Run 1–2 byte tidak dikodekan sebagai run karena tidak menghemat ruang.

### Huffman kanonik

1. Hitung frekuensi tiap nilai byte (0–255).
2. Bangun pohon Huffman dengan min-heap untuk mendapatkan panjang kode tiap simbol.
3. Batasi panjang kode maksimal 15 bit. Kalau ada yang melebihi, frekuensi diratakan lalu pohon dibangun ulang.
4. Bentuk kode kanonik dari panjang kode saja.

Payload berisi tabel panjang kode 128 byte (4 bit per simbol) diikuti bitstream. Hanya panjang yang disimpan, bukan seluruh pohon. Dekoder memakai tabel lookup berukuran `2^panjang_maks`, jadi satu simbol didekode dalam satu langkah.

### LZ77 (gaya LZSS)

| Parameter | Nilai |
|---|---|
| Jendela geser | 65.535 byte |
| Panjang match | 4 sampai 259 byte |
| Pencarian | Hash chain, maksimal 32 kandidat per posisi |

Setiap 8 token didahului 1 byte flag (bit = 1 berarti match). Literal berupa 1 byte apa adanya. Match berupa offset `u16` ditambah (panjang − 4) `u8`, total 3 byte. Match yang menimpa dirinya sendiri (offset lebih kecil dari panjang, misalnya `AAAAAAAA`) ditangani dengan benar saat dekode.

### LZ77+Huffman

Keluaran LZ77 dipadatkan lagi dengan Huffman, mirip prinsip DEFLATE. Payload diawali 4 byte panjang data LZ77, diikuti payload Huffman. Metode ini sering menang pada teks dan data terstruktur karena literal dan byte offset punya distribusi yang tidak merata.

## Format arsip

Format `.kres` versi 2, semua angka little-endian.

```
Header : "KRES" | versi u8 (=2) | mode u8 | jumlah entri u32
Entri  : tipe u8 (0 file, 1 folder) | panjang_nama u16 | nama UTF-8 ("/" pemisah)
         | mtime f64
         | [khusus file] ukuran_asli u64 | blok... | crc32 u32
Blok   : metode u8 | panjang_asli u32 | panjang_payload u32 | payload
```

| Field | Keterangan |
|---|---|
| `mode` | 0 = arsip satu file, 1 = folder atau banyak item |
| `nama` | Path relatif dengan `/` sebagai pemisah. Entri induk selalu muncul sebelum anaknya |
| `mtime` | Waktu modifikasi (detik epoch). Dipulihkan saat ekstraksi, termasuk folder |
| `crc32` | CRC32 dari seluruh isi file asli |
| `metode` | 0 mentah, 1 RLE, 2 Huffman, 3 LZ77, 4 LZ77+Huffman |

Catatan kompatibilitas: arsip versi 1 dari versi awal program memakai header berbeda dan tidak bisa dibuka. Saat membuka arsip, ekstensi `.kres`, `.huff`, dan `.rle` dikenali, tapi arsip baru selalu disimpan sebagai `.kres`.

## Keamanan dan keandalan

| Mekanisme | Fungsi |
|---|---|
| CRC32 per file | Data rusak terdeteksi saat ekstrak dan tes. File hasil ekstrak yang gagal dihapus |
| Anti path traversal | Nama seperti `../x`, path absolut, atau yang memuat `\` atau `:` ditolak, jadi arsip dari pihak lain tidak bisa menulis di luar folder tujuan |
| Batas ukuran blok | Panjang blok dan payload dicek sebelum dibaca, supaya header yang dimanipulasi tidak menghabiskan memori |
| Validasi dekoder | Offset LZ77 tidak valid, bitstream Huffman rusak, dan data terpotong dilaporkan sebagai error, bukan crash |
| Pembersihan | Kompresi yang dibatalkan atau gagal menghapus arsip yang belum selesai |
| Proteksi diri | Arsip tidak bisa dimasukkan ke dirinya sendiri. Nama ganda dalam satu arsip ditolak |
| Thread terpisah | Proses berjalan di thread latar, jadi jendela tidak hang |

EvArch **tidak** mengenkripsi data. CRC32 hanya mendeteksi kerusakan acak, bukan pengubahan yang disengaja.

## Memakai EvArch sebagai modul Python

Bagian algoritma dan container tidak mengimpor Tkinter, jadi bisa dipakai tanpa GUI.

```python
import EvArch

# Kompres satu atau banyak file/folder
hasil = EvArch.compress(["laporan.docx", "foto"], "paket.kres")
print(hasil["orig_total"], hasil["comp_total"], hasil["secs"])

# Lihat isi arsip tanpa mengekstrak
info = EvArch.list_archive("paket.kres")
for e in info["entries"]:
    print(e["arc"], e["size"], e["method"])

# Ekstrak semua, atau hanya sebagian
EvArch.decompress("paket.kres", "hasil_ekstrak")
EvArch.decompress("paket.kres", "hasil_ekstrak", select=["foto/liburan"])

# Tes tanpa menulis file
EvArch.decompress("paket.kres", None)
```

| Fungsi | Keterangan |
|---|---|
| `compress(sources, dst, progress=None, cancel=None)` | `sources` berupa path atau daftar path. Mengembalikan dict berisi `files`, `orig_total`, `comp_total`, `secs`, `dst`, `tally` |
| `decompress(src, out_dir, progress=None, cancel=None, select=None)` | `out_dir=None` berarti hanya tes CRC32. `select` berupa daftar nama atau prefix folder di dalam arsip |
| `list_archive(src)` | Mengembalikan `{"mode", "entries"}`. Tiap entri berisi `etype`, `arc`, `size`, `csize`, `mtime`, `method` |
| `find_conflicts(entries, out_dir, select=None)` | Daftar file di arsip yang sudah ada di folder tujuan |
| `encode_best(data)` | Mengembalikan `(kode_metode, payload)` terkecil untuk satu blok |

`progress` dipanggil dengan `(selesai, total, nama, byte_lain)`. `cancel` berupa `threading.Event`, dan kalau di-set, proses melempar `Cancelled`. Kesalahan arsip dilaporkan lewat `KresError`.

## Pengujian

```bash
python EvArch.py --selftest
```

Tes mandiri memeriksa semua yang tercantum di bagian [Contoh hasil uji](#contoh-hasil-uji). Keluaran akhir `SEMUA TES LULUS` berarti semua pemeriksaan berhasil. Kode keluar proses `0` untuk lulus dan `1` untuk gagal, jadi bisa dipakai di CI.

## Keterbatasan

- **Kecepatan.** Implementasi Python murni, kompresi LZ77 berjalan kira-kira 1–2 MB/detik. File ratusan MB akan terasa lama.
- **Rasio.** Lebih rendah dari 7-Zip dan WinRAR karena jendela hanya 64 KB dan belum ada pemodelan statistik lanjutan. Pada teks atau log, mereka bisa 2–3 kali lebih kecil.
- **File yang sudah terkompresi.** JPG, PNG, MP3, MP4, ZIP, PDF, DOCX, dan XLSX hampir tidak mengecil. Itu sifat datanya, bukan bug.
- **Fitur belum ada.** Enkripsi atau password, pemecahan arsip (split), serta menambah atau menghapus file di arsip yang sudah ada.
- **Kompatibilitas.** Arsip `.kres` hanya bisa dibuka oleh EvArch, dan arsip v1 tidak didukung.
- **File berubah saat dikompres.** Kalau ukuran file berubah saat dibaca, proses gagal dengan pesan error.

## Pemecahan masalah

| Masalah | Penyebab dan solusi |
|---|---|
| `Tkinter tidak ditemukan` | Python dipasang tanpa Tk. Pasang ulang dengan opsi **tcl/tk and IDLE**. Di Linux: `sudo apt install python3-tk` |
| SmartScreen atau antivirus memperingatkan `EvArch.exe` | Program buatan PyInstaller yang tidak bertanda tangan digital sering dicurigai. Bangun sendiri dari source kalau ragu, atau tambahkan pengecualian |
| `Ini bukan arsip EvArch yang valid` | File bukan arsip `.kres`, atau header rusak |
| `Versi arsip tidak didukung` | Arsip dibuat dengan versi awal EvArch (format v1) |
| `CRC32 tidak cocok` | Arsip rusak atau terpotong, misalnya unduhan tidak lengkap. Buat ulang arsipnya |
| `Nama berbahaya di dalam arsip` | Arsip memuat nama dengan `..`, path absolut, atau karakter terlarang. Jangan diekstrak kalau asalnya tidak dipercaya |
| `Nama ganda di dalam arsip` | Dua sumber punya nama sama di level teratas, misalnya dua `data.txt` dari folder berbeda. Ganti nama salah satunya |
| Rasio kompresi negatif | File terlalu kecil atau tidak bisa dipadatkan, dan tambahan header lebih besar dari penghematan |
| Proses terasa lama | Normal untuk file besar. Lihat [Keterbatasan](#keterbatasan) |

## Rencana pengembangan

- [ ] Jendela LZ77 lebih besar dan pemodelan statistik lanjutan untuk rasio yang lebih baik
- [ ] Kompresi paralel (multiprocessing) supaya lebih cepat
- [ ] Enkripsi dengan password
- [ ] Menambah atau menghapus file dalam arsip yang sudah ada
- [ ] Pemecahan arsip menjadi beberapa bagian (split)
