#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
EvArch - mini WinRAR / 7-Zip buatan sendiri (Python + Tkinter).

Fitur
  * Tambah file / folder / banyak item sekaligus ke arsip .kres, ekstrak balik 100% identik
  * Metode kompresi dipilih OTOMATIS per blok data (1 MiB): RLE, Huffman, LZ77 atau
    LZ77+Huffman - mana yang paling kecil. Kalau tidak ada yang lebih kecil, blok disimpan mentah.
  * Semua algoritma ditulis dari nol (zlib hanya dipakai untuk checksum CRC32)
  * Tes arsip (cek CRC32 tanpa menulis file), ekstrak sebagian, lihat isi arsip seperti 7-Zip
  * Ringkasan: ukuran asli, ukuran hasil, rasio kompresi (%), waktu, metode yang dipakai

Jalankan:    python evarch.py
Tes mandiri: python evarch.py --selftest

Format arsip v2 (little-endian)
  Header : "KRES" | versi u8 (=2) | mode u8 (0 = 1 file, 1 = folder/banyak item) | jumlah entri u32
  Entri  : tipe u8 (0 file, 1 folder) | panjang_nama u16 | nama utf-8 ("/" pemisah) | mtime f64
           | [file: ukuran_asli u64 | blok... | crc32 u32]
  Blok   : metode u8 | panjang_asli u32 | panjang_payload u32 | payload
           metode 0 = mentah, 1 = RLE, 2 = Huffman, 3 = LZ77, 4 = LZ77+Huffman
"""

import os
import sys
import struct
import time
import zlib
import heapq
import threading
import queue
import subprocess
from array import array
from collections import Counter

try:
    import tkinter as tk
    from tkinter import ttk, filedialog, messagebox
except ImportError:          # tanpa Tk (mis. server) -> inti algoritma tetap bisa dipakai
    tk = None

# ----------------------------------------------------------------------------
# Konstanta
# ----------------------------------------------------------------------------
APP_NAME = "EvArch"
MAGIC = b"KRES"
VERSION = 1
ARC_EXT = ".kres"
ARC_EXTS = (".kres", ".huff", ".rle")      # ekstensi yang dikenali saat membuka arsip
BLOCK_SIZE = 1 << 20                       # 1 MiB per blok

M_RAW, M_RLE, M_HUFF, M_LZ, M_LZH = 0, 1, 2, 3, 4
METHOD_NAMES = {M_RAW: "Simpan", M_RLE: "RLE", M_HUFF: "Huffman", M_LZ: "LZ77", M_LZH: "LZ77+Huffman"}


class KresError(Exception):
    """Arsip rusak / input tidak valid."""


class Cancelled(Exception):
    """Pengguna menekan Batal."""


# ----------------------------------------------------------------------------
# Algoritma 1: RLE (varian PackBits)
#   kontrol < 128  -> (kontrol+1) byte literal menyusul
#   kontrol >= 128 -> byte berikutnya diulang (kontrol-128+3) kali  (3..130)
# ----------------------------------------------------------------------------
def _flush_literals(out, data, s, e):
    while s < e:
        k = min(128, e - s)
        out.append(k - 1)
        out += data[s:s + k]
        s += k


def rle_encode(data):
    out = bytearray()
    n = len(data)
    i = 0
    lit_start = 0
    while i < n:
        b = data[i]
        j = i + 1
        while j < n and data[j] == b and j - i < 130:
            j += 1
        if j - i >= 3:
            _flush_literals(out, data, lit_start, i)
            out.append(128 + (j - i) - 3)
            out.append(b)
            lit_start = j
        i = j
    _flush_literals(out, data, lit_start, n)
    return bytes(out)


def rle_decode(payload, raw_len):
    out = bytearray()
    i = 0
    n = len(payload)
    while i < n:
        c = payload[i]
        i += 1
        if c < 128:
            k = c + 1
            out += payload[i:i + k]
            i += k
        else:
            out += payload[i:i + 1] * (c - 128 + 3)
            i += 1
    if len(out) != raw_len:
        raise ValueError("data RLE rusak")
    return bytes(out)


# ----------------------------------------------------------------------------
# Algoritma 2: Huffman kanonik (panjang kode maks 15 bit)
#   Payload = 128 byte tabel panjang kode (nibble per simbol) + bitstream.
# ----------------------------------------------------------------------------
MAX_CODE_LEN = 15


def _huff_lengths(freq):
    f = list(freq)
    while True:
        syms = [s for s in range(256) if f[s] > 0]
        lens = [0] * 256
        if len(syms) == 1:                       # hanya 1 jenis byte -> kode 1 bit
            lens[syms[0]] = 1
            return lens
        heap = [(f[s], s) for s in syms]
        heapq.heapify(heap)
        parent = {}
        nxt = 256
        while len(heap) > 1:
            f1, a = heapq.heappop(heap)
            f2, b = heapq.heappop(heap)
            parent[a] = nxt
            parent[b] = nxt
            heapq.heappush(heap, (f1 + f2, nxt))
            nxt += 1
        depth = {nxt - 1: 0}
        for node in range(nxt - 2, -1, -1):      # anak selalu ber-id lebih kecil dari induk
            if node in parent:
                depth[node] = depth[parent[node]] + 1
        for s in syms:
            lens[s] = depth[s]
        if max(lens) <= MAX_CODE_LEN:
            return lens
        f = [max(1, x >> 1) if x else 0 for x in f]   # ratakan frekuensi, ulangi


def _canon_codes(lens):
    order = sorted((l, s) for s, l in enumerate(lens) if l)
    codes = {}
    code = 0
    prev = order[0][0]
    for l, s in order:
        code <<= (l - prev)
        prev = l
        codes[s] = (code, l)
        code += 1
    return codes


def huff_encode(data):
    cnt = Counter(data)
    lens = _huff_lengths([cnt.get(i, 0) for i in range(256)])
    table = [""] * 256
    for s, (c, l) in _canon_codes(lens).items():
        table[s] = format(c, "0%db" % l)
    bits = "".join(map(table.__getitem__, data))
    pad = (-len(bits)) % 8
    if pad:
        bits += "0" * pad
    body = int(bits, 2).to_bytes(len(bits) // 8, "big")
    header = bytes((lens[2 * i] << 4) | lens[2 * i + 1] for i in range(128))
    return header + body


def huff_decode(payload, raw_len):
    if len(payload) < 128:
        raise ValueError("data Huffman rusak")
    lens = []
    for b in payload[:128]:
        lens.append(b >> 4)
        lens.append(b & 15)
    if not any(lens):
        raise ValueError("data Huffman rusak")
    maxl = max(lens)
    size = 1 << maxl
    sym_t = [0] * size
    len_t = [0] * size
    for s, (c, l) in _canon_codes(lens).items():
        start = c << (maxl - l)
        cnt = 1 << (maxl - l)
        if start + cnt > size:
            raise ValueError("tabel Huffman rusak")
        sym_t[start:start + cnt] = [s] * cnt
        len_t[start:start + cnt] = [l] * cnt
    data = bytes(payload[128:]) + b"\x00" * 8
    out = bytearray(raw_len)
    mask = size - 1
    acc = 0
    nacc = 0
    pos = 0
    from_bytes = int.from_bytes
    for k in range(raw_len):
        if nacc < maxl:                          # isi ulang 32 bit sekaligus
            acc = ((acc & ((1 << nacc) - 1)) << 32) | from_bytes(data[pos:pos + 4], "big")
            pos += 4
            nacc += 32
        idx = (acc >> (nacc - maxl)) & mask
        l = len_t[idx]
        if not l:
            raise ValueError("bitstream Huffman rusak")
        out[k] = sym_t[idx]
        nacc -= l
    return bytes(out)


# ----------------------------------------------------------------------------
# Algoritma 3: LZ77 (gaya LZSS) - jendela 64 KB, hash chain
#   Tiap 8 token didahului 1 byte flag (bit=1 -> match).
#   Literal = 1 byte.  Match = offset u16 (1..65535) + (panjang-4) u8  -> panjang 4..259
# ----------------------------------------------------------------------------
LZ_WINDOW = 65535
LZ_MIN = 4
LZ_MAX = 259
LZ_CHAIN = 32
_LZ_TOKEN = struct.Struct("<HB")


def lz_encode(data):
    n = len(data)
    head = array("i", [-1]) * 65536
    prev = array("i", [-1]) * n
    out = bytearray()
    buf = bytearray()
    flags = 0
    cnt = 0
    limit = n - LZ_MIN
    pack = _LZ_TOKEN.pack

    def hash_at(p):
        v = data[p] | (data[p + 1] << 8) | (data[p + 2] << 16) | (data[p + 3] << 24)
        return ((v * 2654435761) >> 15) & 0xFFFF

    i = 0
    while i < n:
        best_len = 0
        best_off = 0
        hv = -1
        if i <= limit:
            hv = hash_at(i)
            cand = head[hv]
            maxl = n - i
            if maxl > LZ_MAX:
                maxl = LZ_MAX
            chain = LZ_CHAIN
            while cand >= 0 and chain:
                if i - cand > LZ_WINDOW:
                    break
                if data[cand + best_len] == data[i + best_len]:
                    l = 0
                    while l < maxl and data[cand + l] == data[i + l]:
                        l += 1
                    if l > best_len:
                        best_len = l
                        best_off = i - cand
                        if l >= maxl:
                            break
                cand = prev[cand]
                chain -= 1
        if best_len >= LZ_MIN:
            flags |= 1 << cnt
            buf += pack(best_off, best_len - LZ_MIN)
            end = i + best_len
            for p in range(i, end):
                if p <= limit:
                    h = hash_at(p)
                    prev[p] = head[h]
                    head[h] = p
            i = end
        else:
            buf.append(data[i])
            if hv >= 0:
                prev[i] = head[hv]
                head[hv] = i
            i += 1
        cnt += 1
        if cnt == 8:
            out.append(flags)
            out += buf
            flags = 0
            cnt = 0
            buf = bytearray()
    if cnt:
        out.append(flags)
        out += buf
    return bytes(out)


def lz_decode(payload, raw_len):
    out = bytearray()
    i = 0
    n = len(payload)
    try:
        while i < n and len(out) < raw_len:
            flags = payload[i]
            i += 1
            for bit in range(8):
                if len(out) >= raw_len or i >= n:
                    break
                if (flags >> bit) & 1:
                    off = payload[i] | (payload[i + 1] << 8)
                    ln = payload[i + 2] + LZ_MIN
                    i += 3
                    if off == 0 or off > len(out):
                        raise ValueError("offset LZ77 tidak valid")
                    start = len(out) - off
                    if off >= ln:
                        out += out[start:start + ln]
                    else:                        # match yang menimpa dirinya (pola berulang)
                        pat = bytes(out[start:])
                        out += (pat * (ln // off + 1))[:ln]
                else:
                    out.append(payload[i])
                    i += 1
    except IndexError:
        raise ValueError("data LZ77 terpotong")
    if len(out) != raw_len:
        raise ValueError("data LZ77 rusak")
    return bytes(out)


# ----------------------------------------------------------------------------
# Metode 4: LZ77 + Huffman (keluaran LZ77 dipadatkan lagi oleh Huffman)
# ----------------------------------------------------------------------------
def lzh_pack(lz):
    return struct.pack("<I", len(lz)) + huff_encode(lz)


def lzh_decode(payload, raw_len):
    if len(payload) < 4:
        raise ValueError("data LZ77+Huffman rusak")
    (n,) = struct.unpack("<I", payload[:4])
    if n > raw_len * 2 + 64:
        raise ValueError("data LZ77+Huffman rusak")
    return lz_decode(huff_decode(payload[4:], n), raw_len)


DECODERS = {M_RLE: rle_decode, M_HUFF: huff_decode, M_LZ: lz_decode, M_LZH: lzh_decode}

LZ_PROBE = 65536          # sampel untuk menebak apakah data layak dicoba LZ77
LZ_PROBE_RATIO = 0.97


def encode_best(data):
    """Coba semua metode pada satu blok dan ambil yang paling kecil -> (metode, payload)."""
    best_m, best = M_RAW, data
    r = rle_encode(data)
    if len(r) < len(best):
        best_m, best = M_RLE, r
    h = huff_encode(data)
    if len(h) < len(best):
        best_m, best = M_HUFF, h
    try_lz = True
    if len(data) > LZ_PROBE:                     # blok besar: cek dulu sampel kecil (hemat waktu
        sample = data[:LZ_PROBE]                 # untuk file yang sudah terkompresi, mis. jpg/mp4/zip)
        try_lz = len(lz_encode(sample)) < LZ_PROBE_RATIO * LZ_PROBE
    if try_lz:
        lz = lz_encode(data)
        if len(lz) < len(best):
            best_m, best = M_LZ, lz
        if len(lz) > 16:
            lh = lzh_pack(lz)
            if len(lh) < len(best):
                best_m, best = M_LZH, lh
    return best_m, best


def _method_label(tally):
    """tally {metode: byte asli} -> teks, mis. 'LZ77+Huffman' atau 'Huffman / Simpan'."""
    if not tally:
        return ""
    order = sorted(tally, key=lambda m: -tally[m])
    names = [METHOD_NAMES[m] for m in order]
    return " / ".join(names[:2]) + (" +%d" % (len(names) - 2) if len(names) > 2 else "")


# ----------------------------------------------------------------------------
# Container: tambah / ekstrak file & folder
# ----------------------------------------------------------------------------
def _collect_one(src, skip_abs):
    """-> daftar (tipe, nama_arsip, path, ukuran, mtime). Induk selalu muncul sebelum anak."""
    src = os.path.abspath(src)
    if os.path.isfile(src):
        st = os.stat(src)
        return [(0, os.path.basename(src), src, st.st_size, st.st_mtime)]
    if not os.path.isdir(src):
        raise KresError("Sumber tidak ditemukan: " + src)
    root = os.path.basename(src.rstrip("\\/")) or "root"
    entries = [(1, root, src, 0, os.stat(src).st_mtime)]
    for dirpath, dirnames, filenames in os.walk(src):
        dirnames.sort()
        filenames.sort()
        rel = os.path.relpath(dirpath, src)
        base = root if rel == "." else root + "/" + rel.replace(os.sep, "/")
        for d in dirnames:
            p = os.path.join(dirpath, d)
            try:
                entries.append((1, base + "/" + d, p, 0, os.stat(p).st_mtime))
            except OSError:
                pass
        for f in filenames:
            p = os.path.join(dirpath, f)
            if skip_abs and os.path.abspath(p) == skip_abs:
                continue                         # jangan masukkan arsip hasil ke dirinya sendiri
            try:
                if not os.path.isfile(p):
                    continue
                st = os.stat(p)
            except OSError:
                continue
            entries.append((0, base + "/" + f, p, st.st_size, st.st_mtime))
    return entries


def _collect(sources, skip_abs):
    entries = []
    seen = set()
    for src in sources:
        if skip_abs and os.path.abspath(src) == skip_abs:
            raise KresError("File arsip tidak boleh sama dengan salah satu sumber")
        for e in _collect_one(src, skip_abs):
            if e[1] in seen:
                raise KresError("Nama ganda di dalam arsip: " + e[1])
            seen.add(e[1])
            entries.append(e)
    single_file = len(sources) == 1 and len(entries) == 1 and entries[0][0] == 0
    return entries, (0 if single_file else 1)


def compress(sources, dst, progress=None, cancel=None):
    """Kompres file/folder (str atau list path) ke arsip `dst`, metode dipilih otomatis per blok.
    progress(selesai, total, nama, byte_hasil_sejauh_ini); cancel = threading.Event."""
    if isinstance(sources, (str, os.PathLike)):
        sources = [os.fspath(sources)]
    sources = [os.fspath(s) for s in sources]
    if not sources:
        raise KresError("Tidak ada yang dikompres")
    dst_abs = None if dst == os.devnull else os.path.abspath(dst)
    entries, mode = _collect(sources, dst_abs)
    total = sum(e[3] for e in entries if e[0] == 0)
    files = []
    tally_all = {}
    done = 0
    written = 0
    t_all = time.perf_counter()
    try:
        with open(dst, "wb") as fo:
            head = MAGIC + struct.pack("<BBI", VERSION, mode, len(entries))
            fo.write(head)
            written += len(head)
            for etype, arc, path, size, mtime in entries:
                name_b = arc.encode("utf-8")
                hdr = struct.pack("<BH", etype, len(name_b)) + name_b + struct.pack("<d", mtime)
                if etype == 0:
                    hdr += struct.pack("<Q", size)
                fo.write(hdr)
                e_bytes = len(hdr)
                written += len(hdr)
                if etype == 0:
                    t0 = time.perf_counter()
                    crc = 0
                    remaining = size
                    tally = {}
                    with open(path, "rb") as fi:
                        while remaining > 0:
                            if cancel is not None and cancel.is_set():
                                raise Cancelled()
                            chunk = fi.read(min(BLOCK_SIZE, remaining))
                            if not chunk:
                                raise KresError("File berubah saat dibaca: " + path)
                            remaining -= len(chunk)
                            crc = zlib.crc32(chunk, crc)
                            method, payload = encode_best(chunk)
                            fo.write(struct.pack("<BII", method, len(chunk), len(payload)))
                            fo.write(payload)
                            e_bytes += 9 + len(payload)
                            written += 9 + len(payload)
                            tally[method] = tally.get(method, 0) + len(chunk)
                            tally_all[method] = tally_all.get(method, 0) + len(chunk)
                            done += len(chunk)
                            if progress:
                                progress(done, total, arc, written)
                    fo.write(struct.pack("<I", crc & 0xFFFFFFFF))
                    e_bytes += 4
                    written += 4
                    files.append((arc, size, e_bytes, time.perf_counter() - t0, _method_label(tally)))
    except BaseException:
        if dst_abs and os.path.exists(dst):
            try:
                os.remove(dst)
            except OSError:
                pass
        raise
    return {"mode": "compress", "files": files, "orig_total": total, "comp_total": written,
            "secs": time.perf_counter() - t_all, "dst": dst, "tally": tally_all}


def _read_exact(f, n):
    b = f.read(n)
    if len(b) != n:
        raise KresError("Arsip rusak atau terpotong")
    return b


def _read_header(f):
    if _read_exact(f, 4) != MAGIC:
        raise KresError("Ini bukan arsip EvArch yang valid")
    ver, mode, count = struct.unpack("<BBI", _read_exact(f, 6))
    if ver != VERSION:
        raise KresError("Versi arsip tidak didukung")
    return mode, count


def _read_entry_head(f):
    etype, plen = struct.unpack("<BH", _read_exact(f, 3))
    try:
        arc = _read_exact(f, plen).decode("utf-8")
    except UnicodeDecodeError:
        raise KresError("Nama di arsip rusak")
    (mtime,) = struct.unpack("<d", _read_exact(f, 8))
    size = 0
    if etype == 0:
        (size,) = struct.unpack("<Q", _read_exact(f, 8))
    elif etype != 1:
        raise KresError("Tipe entri tidak dikenal")
    return etype, arc, mtime, size


def _safe_target(out_dir, arc):
    """Cegah path traversal ('../', path absolut, dll) dari arsip yang dimanipulasi."""
    parts = arc.split("/")
    if (not arc or arc.startswith("/") or "\\" in arc or ":" in arc
            or any(p in ("", ".", "..") for p in parts)):
        raise KresError("Nama berbahaya di dalam arsip: %r" % arc)
    base = os.path.abspath(out_dir)
    target = os.path.abspath(os.path.join(base, *parts))
    if os.path.commonpath([base, target]) != base:
        raise KresError("Nama berbahaya di dalam arsip: %r" % arc)
    return target


def _match(arc, select):
    """select = None (semua) atau daftar nama/prefix folder di dalam arsip."""
    if not select:
        return True
    for p in select:
        if arc == p or arc.startswith(p + "/"):
            return True
    return False


def list_archive(src):
    """-> {"mode", "entries": [{etype, arc, size, csize, mtime, method}]} tanpa mendekompres isi."""
    with open(src, "rb") as fi:
        mode, count = _read_header(fi)
        items = []
        for _ in range(count):
            e0 = fi.tell()
            etype, arc, mtime, size = _read_entry_head(fi)
            tally = {}
            if etype == 0:
                got = 0
                while got < size:
                    m, rlen, plen = struct.unpack("<BII", _read_exact(fi, 9))
                    fi.seek(plen, 1)
                    got += rlen
                    tally[m] = tally.get(m, 0) + rlen
                fi.seek(4, 1)
            items.append({"etype": etype, "arc": arc, "size": size, "csize": fi.tell() - e0,
                          "mtime": mtime, "method": _method_label(tally)})
    return {"mode": mode, "entries": items}


def find_conflicts(entries, out_dir, select=None):
    """Nama file di arsip yang sudah ada di folder tujuan."""
    return [e["arc"] for e in entries
            if e["etype"] == 0 and _match(e["arc"], select)
            and os.path.exists(_safe_target(out_dir, e["arc"]))]


def decompress(src, out_dir, progress=None, cancel=None, select=None):
    """Ekstrak arsip ke `out_dir` (opsional hanya `select`). out_dir=None -> hanya tes CRC32.
    progress(byte_arsip_terbaca, ukuran_arsip, nama, byte_hasil)."""
    arc_size = os.path.getsize(src)
    t_all = time.perf_counter()
    files = []
    dirs = []
    produced = 0
    tally_all = {}
    with open(src, "rb") as fi:
        _mode, count = _read_header(fi)
        for _ in range(count):
            e0 = fi.tell()
            etype, arc, mtime, size = _read_entry_head(fi)
            want = _match(arc, select)
            target = _safe_target(out_dir, arc) if (out_dir and want) else None
            if etype == 1:
                if target:
                    os.makedirs(target, exist_ok=True)
                    dirs.append((target, mtime))
                continue
            if not want:                         # lewati isi file yang tidak dipilih
                got = 0
                while got < size:
                    _m, rlen, plen = struct.unpack("<BII", _read_exact(fi, 9))
                    fi.seek(plen, 1)
                    got += rlen
                fi.seek(4, 1)
                continue
            t0 = time.perf_counter()
            fo = None
            if target:
                os.makedirs(os.path.dirname(target), exist_ok=True)
                fo = open(target, "wb")
            ok = False
            tally = {}
            try:
                crc = 0
                got = 0
                while got < size:
                    if cancel is not None and cancel.is_set():
                        raise Cancelled()
                    method, rlen, plen = struct.unpack("<BII", _read_exact(fi, 9))
                    if rlen > BLOCK_SIZE or plen > 2 * BLOCK_SIZE + 64:
                        raise KresError("Blok rusak pada: " + arc)
                    payload = _read_exact(fi, plen)
                    if method == M_RAW:
                        raw = payload
                    elif method in DECODERS:
                        try:
                            raw = DECODERS[method](payload, rlen)
                        except (ValueError, IndexError, struct.error):
                            raise KresError("Data terkompresi rusak pada: " + arc)
                    else:
                        raise KresError("Metode blok tidak dikenal")
                    if len(raw) != rlen:
                        raise KresError("Panjang blok tidak cocok pada: " + arc)
                    got += rlen
                    if got > size:
                        raise KresError("Ukuran file tidak cocok pada: " + arc)
                    crc = zlib.crc32(raw, crc)
                    if fo:
                        fo.write(raw)
                    tally[method] = tally.get(method, 0) + rlen
                    tally_all[method] = tally_all.get(method, 0) + rlen
                    produced += rlen
                    if progress:
                        progress(fi.tell(), arc_size, arc, produced)
                (stored,) = struct.unpack("<I", _read_exact(fi, 4))
                if (crc & 0xFFFFFFFF) != stored:
                    raise KresError("CRC32 tidak cocok (data rusak): " + arc)
                ok = True
            finally:
                if fo:
                    fo.close()
                if not ok and target and os.path.exists(target):
                    try:
                        os.remove(target)
                    except OSError:
                        pass
            if target:
                try:
                    os.utime(target, (mtime, mtime))
                except OSError:
                    pass
            files.append((arc, size, fi.tell() - e0, time.perf_counter() - t0, _method_label(tally)))
    for target, mtime in reversed(dirs):         # mtime folder diset terakhir (terdalam dulu)
        try:
            os.utime(target, (mtime, mtime))
        except OSError:
            pass
    return {"mode": "extract" if out_dir else "test", "files": files,
            "orig_total": sum(f[1] for f in files), "files_comp": sum(f[2] for f in files),
            "comp_total": arc_size, "secs": time.perf_counter() - t_all,
            "out_dir": out_dir, "src": src, "tally": tally_all}


# ----------------------------------------------------------------------------
# Format tampilan
# ----------------------------------------------------------------------------
def fmt_size(n):
    x = float(n)
    for u in ("B", "KB", "MB", "GB"):
        if x < 1024:
            return "%d B" % x if u == "B" else "%.2f %s" % (x, u)
        x /= 1024
    return "%.2f TB" % x


def fmt_num(n):
    return "{:,}".format(int(n)).replace(",", ".")


def fmt_time(s):
    return "%.0f ms" % (s * 1000) if s < 1 else "%.2f s" % s


def fmt_hms(s):
    s = int(max(0, s))
    return "%02d:%02d:%02d" % (s // 3600, (s // 60) % 60, s % 60)


def fmt_date(ts):
    try:
        return time.strftime("%Y-%m-%d %H:%M", time.localtime(ts))
    except (OSError, OverflowError, ValueError):
        return ""


def ratio_saved(orig, comp):
    """Rasio kompresi (%) = penghematan ruang = (1 - hasil/asli) x 100."""
    return (1.0 - comp / orig) * 100.0 if orig else 0.0


# ----------------------------------------------------------------------------
# GUI 
# ----------------------------------------------------------------------------
if tk is not None:
    BG = "#f0f0f0"
    FONT = ("Segoe UI", 9)
    FONT_B = ("Segoe UI", 9, "bold")

    def _center(win, parent):
        win.update_idletasks()
        w, h = win.winfo_reqwidth(), win.winfo_reqheight()
        x = parent.winfo_rootx() + (parent.winfo_width() - w) // 2
        y = parent.winfo_rooty() + (parent.winfo_height() - h) // 3
        win.geometry("+%d+%d" % (max(x, 0), max(y, 0)))

    def _modal(win):
        try:
            win.wait_visibility()
            win.grab_set()
        except tk.TclError:
            pass
        win.focus_set()

    class ToolButton(tk.Frame):
        """Tombol toolbar ikon-di-atas-teks seperti 7-Zip."""
        HOVER = "#d6e6f7"

        def __init__(self, master, text, draw, command):
            super().__init__(master, bg=BG, cursor="hand2")
            self.command = command
            self.enabled = True
            self.draw = draw
            self.cv = tk.Canvas(self, width=36, height=34, bg=BG, highlightthickness=0)
            self.cv.pack(padx=9, pady=(5, 0))
            self.lb = tk.Label(self, text=text, bg=BG, fg="#1a1a1a", font=FONT)
            self.lb.pack(padx=9, pady=(0, 4))
            self.draw(self.cv, True)
            for w in (self, self.cv, self.lb):
                w.bind("<Enter>", self._enter)
                w.bind("<Leave>", self._leave)
                w.bind("<Button-1>", self._click)

        def _paint(self, color):
            for w in (self, self.cv, self.lb):
                w.configure(bg=color)

        def _enter(self, _e):
            if self.enabled:
                self._paint(self.HOVER)

        def _leave(self, _e):
            self._paint(BG)

        def _click(self, _e):
            if self.enabled:
                self.command()

        def set_enabled(self, on):
            if on == self.enabled:
                return
            self.enabled = on
            self.cv.delete("all")
            self.draw(self.cv, on)
            self.lb.configure(fg="#1a1a1a" if on else "#9a9a9a")
            self.configure(cursor="hand2" if on else "arrow")
            self._paint(BG)

    GRAY = "#b0b0b0"

    def draw_add(cv, on):
        c = "#2e9e3e" if on else GRAY
        cv.create_rectangle(5, 14, 31, 21, fill=c, outline="")
        cv.create_rectangle(14, 5, 22, 30, fill=c, outline="")

    def draw_extract(cv, on):
        c = "#1f6fd0" if on else GRAY
        cv.create_rectangle(5, 14, 31, 21, fill=c, outline="")

    def draw_test(cv, on):
        c = "#2e9e3e" if on else GRAY
        cv.create_line(7, 18, 15, 26, 29, 7, width=5, fill=c, capstyle="round", joinstyle="round")

    def draw_info(cv, on):
        c = "#2d7bd8" if on else GRAY
        cv.create_oval(5, 4, 31, 30, fill=c, outline="")
        cv.create_text(18, 17, text="i", fill="white", font=("Segoe UI", 14, "bold"))

    # ------------------------------------------------------------------ dialog Tambah
    class AddDialog(tk.Toplevel):
        def __init__(self, app, default_path, n_items):
            super().__init__(app)
            self.result = None
            self.title("Tambah ke Arsip")
            self.configure(bg=BG)
            self.resizable(False, False)
            self.transient(app)
            body = tk.Frame(self, bg=BG, padx=16, pady=14)
            body.pack()
            tk.Label(body, text="Arsip:", bg=BG, font=FONT).grid(row=0, column=0, sticky="w")
            self.path_var = tk.StringVar(value=default_path)
            ttk.Entry(body, textvariable=self.path_var, width=60).grid(row=1, column=0, sticky="we")
            ttk.Button(body, text="…", width=3, command=self._browse).grid(row=1, column=1, padx=(6, 0))
            info = tk.Frame(body, bg=BG)
            info.grid(row=2, column=0, columnspan=2, sticky="w", pady=(12, 4))
            for r, (k, v) in enumerate((("Format arsip:", "EvArch (%s)" % ARC_EXT),
                                        ("Metode kompresi:", "Otomatis - dipilih yang terkecil per blok data"),
                                        ("Sumber:", "%d item terpilih" % n_items))):
                tk.Label(info, text=k, bg=BG, font=FONT, width=16, anchor="w").grid(row=r, column=0, sticky="w")
                tk.Label(info, text=v, bg=BG, font=FONT_B, anchor="w").grid(row=r, column=1, sticky="w")
            self.verify_var = tk.BooleanVar(value=True)
            ttk.Checkbutton(body, text="Verifikasi hasil (CRC32) setelah kompresi",
                            variable=self.verify_var).grid(row=3, column=0, columnspan=2, sticky="w", pady=(6, 0))
            btns = tk.Frame(body, bg=BG)
            btns.grid(row=4, column=0, columnspan=2, sticky="e", pady=(14, 0))
            ok = ttk.Button(btns, text="OK", width=10, command=self._ok)
            ok.pack(side="left")
            ttk.Button(btns, text="Batal", width=10, command=self.destroy).pack(side="left", padx=(8, 0))
            self.bind("<Return>", lambda e: self._ok())
            self.bind("<Escape>", lambda e: self.destroy())
            _center(self, app)

        def _browse(self):
            cur = self.path_var.get()
            p = filedialog.asksaveasfilename(
                parent=self, title="Simpan arsip sebagai", initialdir=os.path.dirname(cur) or None,
                initialfile=os.path.basename(cur), defaultextension=ARC_EXT,
                filetypes=[("Arsip EvArch", "*" + ARC_EXT), ("Semua file", "*.*")])
            if p:
                self.path_var.set(os.path.normpath(p))

        def _ok(self):
            p = self.path_var.get().strip().strip('"')
            if not p:
                return
            if not os.path.splitext(p)[1]:
                p += ARC_EXT
            if os.path.exists(p) and not messagebox.askyesno(
                    "Timpa arsip?", "%s sudah ada.\n\nTimpa?" % os.path.basename(p), parent=self):
                return
            self.result = (os.path.abspath(p), self.verify_var.get())
            self.destroy()

        def show(self):
            _modal(self)
            self.wait_window(self)
            return self.result

    # ------------------------------------------------------------------ dialog Ekstrak
    class ExtractDialog(tk.Toplevel):
        def __init__(self, app, default_dir, n_selected):
            super().__init__(app)
            self.result = None
            self.title("Ekstrak")
            self.configure(bg=BG)
            self.resizable(False, False)
            self.transient(app)
            body = tk.Frame(self, bg=BG, padx=16, pady=14)
            body.pack()
            tk.Label(body, text="Ekstrak ke:", bg=BG, font=FONT).grid(row=0, column=0, sticky="w")
            self.dir_var = tk.StringVar(value=default_dir)
            ttk.Entry(body, textvariable=self.dir_var, width=60).grid(row=1, column=0, sticky="we")
            ttk.Button(body, text="…", width=3, command=self._browse).grid(row=1, column=1, padx=(6, 0))
            tk.Label(body, bg=BG, font=FONT_B, anchor="w",
                     text="Item: " + ("semua isi arsip" if not n_selected else "%d item terpilih" % n_selected)
                     ).grid(row=2, column=0, columnspan=2, sticky="w", pady=(10, 0))
            self.over_var = tk.BooleanVar(value=False)
            ttk.Checkbutton(body, text="Timpa file yang sudah ada tanpa bertanya",
                            variable=self.over_var).grid(row=3, column=0, columnspan=2, sticky="w", pady=(6, 0))
            btns = tk.Frame(body, bg=BG)
            btns.grid(row=4, column=0, columnspan=2, sticky="e", pady=(14, 0))
            ttk.Button(btns, text="OK", width=10, command=self._ok).pack(side="left")
            ttk.Button(btns, text="Batal", width=10, command=self.destroy).pack(side="left", padx=(8, 0))
            self.bind("<Return>", lambda e: self._ok())
            self.bind("<Escape>", lambda e: self.destroy())
            _center(self, app)

        def _browse(self):
            p = filedialog.askdirectory(parent=self, title="Pilih folder tujuan",
                                        initialdir=self.dir_var.get() or None)
            if p:
                self.dir_var.set(os.path.normpath(p))

        def _ok(self):
            d = self.dir_var.get().strip().strip('"')
            if not d:
                return
            self.result = (os.path.abspath(d), self.over_var.get())
            self.destroy()

        def show(self):
            _modal(self)
            self.wait_window(self)
            return self.result

    # ------------------------------------------------------------------ dialog Progres
    class ProgressDialog(tk.Toplevel):
        def __init__(self, app, title, kind):
            super().__init__(app)
            self.app = app
            self.kind = kind
            self.t0 = time.monotonic()
            self.last = (0, 0, "", 0)
            self.title(title)
            self.configure(bg=BG)
            self.resizable(False, False)
            self.transient(app)
            self.protocol("WM_DELETE_WINDOW", app.on_cancel)
            body = tk.Frame(self, bg=BG, padx=16, pady=14)
            body.pack()
            self.v = {k: tk.StringVar(value="-") for k in
                      ("elapsed", "remain", "total", "speed", "done", "ratio")}
            rows = (("Waktu berlalu:", "elapsed", "Total ukuran:", "total"),
                    ("Sisa waktu:", "remain", "Kecepatan:", "speed"),
                    ("Diproses:", "done", "Rasio kompresi:", "ratio"))
            grid = tk.Frame(body, bg=BG)
            grid.pack(fill="x")
            for r, (l1, k1, l2, k2) in enumerate(rows):
                tk.Label(grid, text=l1, bg=BG, font=FONT, anchor="w", width=14).grid(row=r, column=0, sticky="w", pady=1)
                tk.Label(grid, textvariable=self.v[k1], bg=BG, font=FONT_B, anchor="w", width=14).grid(row=r, column=1, sticky="w")
                tk.Label(grid, text=l2, bg=BG, font=FONT, anchor="w", width=14).grid(row=r, column=2, sticky="w", padx=(18, 0))
                tk.Label(grid, textvariable=self.v[k2], bg=BG, font=FONT_B, anchor="w", width=14).grid(row=r, column=3, sticky="w")
            self.file_var = tk.StringVar()
            tk.Label(body, textvariable=self.file_var, bg=BG, font=FONT, anchor="w", width=70).pack(
                fill="x", pady=(12, 4))
            self.pb = ttk.Progressbar(body, length=500, maximum=1000)
            self.pb.pack(fill="x")
            tk.Label(body, text="Metode: otomatis (dipilih terbaik per blok data)" if kind == "compress"
                     else "", bg=BG, fg="#555555", font=FONT, anchor="w").pack(fill="x", pady=(6, 0))
            ttk.Button(body, text="Batal", width=12, command=app.on_cancel).pack(pady=(10, 0))
            _center(self, app)
            _modal(self)

        def set_phase(self, text):
            self.title(text)
            self.pb["value"] = 0
            self.t0 = time.monotonic()
            self.kind = "test"

        def update_prog(self, done, total, name, other):
            self.last = (done, total, name, other)

        def tick(self):
            done, total, name, other = self.last
            el = time.monotonic() - self.t0
            self.v["elapsed"].set(fmt_hms(el))
            self.v["total"].set(fmt_size(total))
            self.v["done"].set(fmt_size(done))
            if el > 0.3 and done:
                speed = done / el
                self.v["speed"].set(fmt_size(speed) + "/s")
                self.v["remain"].set(fmt_hms((total - done) / speed) if total else "-")
            if self.kind == "compress" and done:
                self.v["ratio"].set("%.1f %%" % ratio_saved(done, other))
            elif self.kind != "compress" and other:
                self.v["ratio"].set("%.1f %%" % ratio_saved(other, done))
            self.file_var.set(name)
            self.pb["value"] = 1000.0 * done / total if total else 0

        def close(self):
            try:
                self.grab_release()
            except tk.TclError:
                pass
            self.destroy()

    # ------------------------------------------------------------------ dialog Hasil
    class ResultDialog(tk.Toplevel):
        def __init__(self, app, title, headline, cards, rows, open_path=None):
            super().__init__(app)
            self.app = app
            self.open_path = open_path
            self.title(title)
            self.configure(bg=BG)
            self.transient(app)
            self.minsize(720, 420)
            body = tk.Frame(self, bg=BG, padx=14, pady=12)
            body.pack(fill="both", expand=True)
            tk.Label(body, text=headline, bg=BG, font=("Segoe UI", 11, "bold"), anchor="w").pack(fill="x")
            cf = tk.Frame(body, bg=BG)
            cf.pack(fill="x", pady=(8, 8))
            for i, (cap, val, sub) in enumerate(cards):
                c = tk.Frame(cf, bg="white", highlightbackground="#c8c8c8", highlightthickness=1, padx=10, pady=6)
                c.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else 6, 0))
                cf.columnconfigure(i, weight=1, uniform="c")
                tk.Label(c, text=cap, bg="white", fg="#666666", font=FONT, anchor="w").pack(fill="x")
                tk.Label(c, text=val, bg="white", font=("Segoe UI", 13, "bold"), anchor="w").pack(fill="x")
                tk.Label(c, text=sub, bg="white", fg="#666666", font=("Segoe UI", 8), anchor="w").pack(fill="x")
            wrap = tk.Frame(body, bg=BG)
            wrap.pack(fill="both", expand=True)
            cols = ("orig", "comp", "ratio", "method", "time")
            tr = ttk.Treeview(wrap, columns=cols, show="tree headings", height=8)
            tr.heading("#0", text="Nama")
            tr.column("#0", width=250, stretch=True)
            for c, t, w, a in (("orig", "Asli", 90, "e"), ("comp", "Hasil", 90, "e"), ("ratio", "Rasio", 70, "e"),
                               ("method", "Metode", 110, "w"), ("time", "Waktu", 70, "e")):
                tr.heading(c, text=t)
                tr.column(c, width=w, anchor=a, stretch=False)
            sb = ttk.Scrollbar(wrap, orient="vertical", command=tr.yview)
            tr.configure(yscrollcommand=sb.set)
            tr.pack(side="left", fill="both", expand=True)
            sb.pack(side="left", fill="y")
            for arc, o, cz, secs, method in rows:
                tr.insert("", "end", text=arc, values=(fmt_size(o), fmt_size(cz),
                                                       "%.2f %%" % ratio_saved(o, cz), method, fmt_time(secs)))
            btns = tk.Frame(body, bg=BG)
            btns.pack(fill="x", pady=(10, 0))
            ttk.Button(btns, text="Tutup", width=12, command=self.destroy).pack(side="right")
            if open_path:
                ttk.Button(btns, text="Buka lokasi", width=12,
                           command=lambda: app.reveal(open_path)).pack(side="right", padx=(0, 8))
            self.bind("<Escape>", lambda e: self.destroy())
            _center(self, app)

    # ------------------------------------------------------------------ jendela utama
    class App(tk.Tk):
        TITLES = {"compress": "Menambahkan ke arsip…", "extract": "Mengekstrak…", "test": "Menguji arsip…"}

        def __init__(self):
            super().__init__()
            self.title(APP_NAME)
            self.geometry("960x600")
            self.minsize(780, 420)
            self.configure(bg=BG)
            self.q = queue.Queue()
            self.cancel_ev = threading.Event()
            self.busy = False
            self.dlg = None
            self.job_kind = None
            self.mode = "fs"                         # "fs" (folder biasa) atau "archive"
            self.cwd = os.path.expanduser("~")
            self.arc_path = None
            self.arc_entries = []
            self.arc_prefix = ""
            self.fs_return = None
            self.items = []
            self.sort_key = "name"
            self.sort_rev = False
            self._last_prog = 0.0
            self._style()
            self._make_icons()
            self._build_menu()
            self._build_toolbar()
            self._build_addressbar()
            self._build_list()
            self._build_statusbar()
            self.navigate(self.cwd)
            self.after(50, self._poll)

        # ---------------- tampilan ----------------
        def _style(self):
            s = ttk.Style(self)
            s.theme_use("vista" if "vista" in s.theme_names() else "clam")
            s.configure("Treeview", rowheight=20, font=FONT)
            s.configure("Treeview.Heading", font=FONT)

        def _make_icons(self):
            def img(fn):
                im = tk.PhotoImage(width=16, height=16)
                fn(im)
                return im

            def folder(im):
                im.put("#d19a1c", to=(1, 3, 7, 5))
                im.put("#f3c94f", to=(1, 5, 15, 14))
                im.put("#e6b73a", to=(1, 6, 15, 7))

            def file(im):
                im.put("#7f8793", to=(3, 1, 13, 15))
                im.put("#ffffff", to=(4, 2, 12, 14))
                for y in (5, 7, 9, 11):
                    im.put("#b8bec8", to=(5, y, 11, y + 1))

            def arc(im):
                im.put("#2f5fc4", to=(2, 1, 14, 15))
                for y in range(2, 13, 2):
                    im.put("#ffffff", to=(7, y, 9, y + 1))
                    im.put("#a9c2f2", to=(7, y + 1, 9, y + 2))
            self.icons = {"folder": img(folder), "file": img(file), "archive": img(arc)}

        def _build_menu(self):
            m = tk.Menu(self)
            self.config(menu=m)
            fm = tk.Menu(m, tearoff=0)
            m.add_cascade(label="File", menu=fm)
            fm.add_command(label="Buka arsip…", accelerator="Ctrl+O", command=self.cmd_open_archive)
            fm.add_command(label="Buka folder…", command=self.cmd_open_folder)
            fm.add_separator()
            fm.add_command(label="Tambah ke arsip…", command=self.cmd_add)
            fm.add_command(label="Ekstrak…", command=self.cmd_extract)
            fm.add_command(label="Tes arsip", command=self.cmd_test)
            fm.add_command(label="Info", command=self.cmd_info)
            fm.add_separator()
            fm.add_command(label="Keluar", command=self.destroy)
            em = tk.Menu(m, tearoff=0)
            m.add_cascade(label="Edit", menu=em)
            em.add_command(label="Pilih semua", accelerator="Ctrl+A", command=self.select_all)
            em.add_command(label="Batal pilih", command=lambda: self.tree.selection_set(()))
            vm = tk.Menu(m, tearoff=0)
            m.add_cascade(label="Tampilan", menu=vm)
            vm.add_command(label="Naik satu level", accelerator="Backspace", command=self.go_up)
            vm.add_command(label="Segarkan", accelerator="F5", command=self.refresh)
            hm = tk.Menu(m, tearoff=0)
            m.add_cascade(label="Bantuan", menu=hm)
            hm.add_command(label="Tentang %s" % APP_NAME, command=self.cmd_about)
            self.ctx = tk.Menu(self, tearoff=0)
            self.ctx.add_command(label="Tambah ke arsip…", command=self.cmd_add)
            self.ctx.add_command(label="Ekstrak…", command=self.cmd_extract)
            self.ctx.add_command(label="Tes arsip", command=self.cmd_test)
            self.ctx.add_separator()
            self.ctx.add_command(label="Info", command=self.cmd_info)

        def _build_toolbar(self):
            bar = tk.Frame(self, bg=BG)
            bar.pack(fill="x")
            self.tb = {}
            for key, text, draw, cmd in (("add", "Tambah", draw_add, self.cmd_add),
                                         ("extract", "Ekstrak", draw_extract, self.cmd_extract),
                                         ("test", "Tes", draw_test, self.cmd_test),
                                         ("info", "Info", draw_info, self.cmd_info)):
                b = ToolButton(bar, text, draw, cmd)
                b.pack(side="left", padx=(6 if key == "add" else 0, 0))
                self.tb[key] = b
            tk.Frame(self, bg="#a0a0a0", height=1).pack(fill="x")

        def _build_addressbar(self):
            bar = tk.Frame(self, bg=BG)
            bar.pack(fill="x", padx=6, pady=5)
            ttk.Button(bar, text="←", width=3, command=self.go_up).pack(side="left")
            self.addr = tk.StringVar()
            e = ttk.Entry(bar, textvariable=self.addr)
            e.pack(side="left", fill="x", expand=True, padx=(6, 0))
            e.bind("<Return>", self.on_address)

        def _build_list(self):
            frm = tk.Frame(self, bg=BG)
            frm.pack(fill="both", expand=True, padx=6)
            cols = ("size", "csize", "ratio", "method", "mtime")
            self.tree = ttk.Treeview(frm, columns=cols, show="tree headings", selectmode="extended")
            self.cols_meta = {"#0": ("Nama", 340, "w"), "size": ("Ukuran", 110, "e"),
                              "csize": ("Terkompresi", 110, "e"), "ratio": ("Rasio", 70, "e"),
                              "method": ("Metode", 120, "w"), "mtime": ("Dimodifikasi", 130, "w")}
            for c, (t, w, a) in self.cols_meta.items():
                self.tree.column(c, width=w, anchor=a, stretch=(c == "#0"))
            sb = ttk.Scrollbar(frm, orient="vertical", command=self.tree.yview)
            self.tree.configure(yscrollcommand=sb.set)
            self.tree.pack(side="left", fill="both", expand=True)
            sb.pack(side="left", fill="y")
            self.tree.bind("<<TreeviewSelect>>", self.on_select)
            self.tree.bind("<Double-1>", self.on_dbl)
            self.tree.bind("<Return>", lambda e: self._open_iid(self.tree.focus()))
            self.tree.bind("<BackSpace>", lambda e: self.go_up())
            self.tree.bind("<Control-a>", lambda e: (self.select_all(), "break")[1])
            self.tree.bind("<Button-3>", self.on_context)
            self.tree.bind("<Button-2>", self.on_context)
            self.bind("<F5>", lambda e: self.refresh())
            self.bind("<Control-o>", lambda e: self.cmd_open_archive())

        def _build_statusbar(self):
            tk.Frame(self, bg="#a0a0a0", height=1).pack(fill="x", pady=(6, 0))
            bar = tk.Frame(self, bg=BG)
            bar.pack(fill="x")
            self.st_left = tk.StringVar()
            self.st_right = tk.StringVar()
            tk.Label(bar, textvariable=self.st_left, bg=BG, font=FONT, anchor="w").pack(
                side="left", padx=8, pady=3)
            tk.Label(bar, textvariable=self.st_right, bg=BG, font=FONT, anchor="e").pack(
                side="right", padx=8, pady=3)

        # ---------------- navigasi ----------------
        @staticmethod
        def _drives():
            if os.name != "nt":
                return ["/"]
            import string
            return ["%s:\\" % c for c in string.ascii_uppercase if os.path.exists("%s:\\" % c)]

        def _list_fs(self, path):
            items = []
            if path == "":
                for d in self._drives():
                    items.append({"name": d, "is_dir": True, "size": 0, "csize": 0, "ratio": 0,
                                  "method": "", "mtime": 0, "path": d, "archive": False})
                return items
            with os.scandir(path) as it:
                for de in it:
                    try:
                        is_dir = de.is_dir()
                        st = de.stat()
                    except OSError:
                        continue
                    ext = os.path.splitext(de.name)[1].lower()
                    items.append({"name": de.name, "is_dir": is_dir, "size": 0 if is_dir else st.st_size,
                                  "csize": 0, "ratio": 0, "method": "", "mtime": st.st_mtime,
                                  "path": de.path, "archive": (not is_dir and ext in ARC_EXTS)})
            return items

        def navigate(self, path, select=None):
            path = "" if path == "" else os.path.abspath(path)
            try:
                items = self._list_fs(path)
            except OSError as e:
                messagebox.showerror("Tidak bisa membuka folder", str(e))
                return
            self.mode = "fs"
            self.cwd = path
            self.arc_path = None
            self.arc_prefix = ""
            self.items = items
            self._rebuild(select)

        def open_archive(self, path):
            try:
                info = list_archive(path)
            except Exception as e:
                messagebox.showerror("Tidak bisa membuka arsip", str(e))
                return
            self.mode = "archive"
            self.arc_path = os.path.abspath(path)
            self.arc_entries = info["entries"]
            self.arc_prefix = ""
            self.fs_return = os.path.dirname(self.arc_path)
            self._load_archive_level()
            self._rebuild()

        def _load_archive_level(self):
            prefix = self.arc_prefix
            ch = {}
            for e in self.arc_entries:
                arc = e["arc"]
                if prefix:
                    if not arc.startswith(prefix + "/"):
                        continue
                    rest = arc[len(prefix) + 1:]
                else:
                    rest = arc
                if not rest:
                    continue
                first, sep, _tail = rest.partition("/")
                rec = ch.get(first)
                if rec is None:
                    rec = ch[first] = {"name": first, "is_dir": bool(sep) or e["etype"] == 1, "size": 0,
                                       "csize": 0, "mtime": e["mtime"], "method": "", "ratio": 0,
                                       "path": (prefix + "/" if prefix else "") + first, "archive": False}
                if sep or e["etype"] == 1:
                    rec["is_dir"] = True
                if e["etype"] == 0:
                    rec["size"] += e["size"]
                    rec["csize"] += e["csize"]
                    if not rec["is_dir"]:
                        rec["method"] = e["method"]
                        rec["mtime"] = e["mtime"]
            for rec in ch.values():
                rec["ratio"] = ratio_saved(rec["size"], rec["csize"]) if rec["size"] else 0.0
            self.items = list(ch.values())

        @staticmethod
        def _parent(path):
            p = os.path.abspath(path)
            par = os.path.dirname(p)
            if par == p:
                return "" if os.name == "nt" else None
            return par

        def go_up(self):
            if self.mode == "archive":
                if self.arc_prefix:
                    self.arc_prefix = self.arc_prefix.rpartition("/")[0]
                    self._load_archive_level()
                    self._rebuild()
                else:
                    name = os.path.basename(self.arc_path)
                    self.navigate(self.fs_return or os.path.dirname(self.arc_path), select=name)
                return
            if self.cwd == "":
                return
            par = self._parent(self.cwd)
            if par is not None:
                self.navigate(par, select=os.path.basename(self.cwd.rstrip("\\/")) or self.cwd)

        def refresh(self):
            if self.mode == "archive":
                self.open_archive(self.arc_path)
            else:
                self.navigate(self.cwd)

        def on_address(self, _e=None):
            p = self.addr.get().strip().strip('"')
            if os.path.isdir(p):
                self.navigate(p)
            elif os.path.isfile(p) and os.path.splitext(p)[1].lower() in ARC_EXTS:
                self.open_archive(p)
            else:
                self._update_addr()

        # ---------------- daftar ----------------
        def _sorted_ids(self):
            k = self.sort_key

            def key(i):
                it = self.items[i]
                if k == "name":
                    return it["name"].lower()
                if k == "method":
                    return (it.get("method") or "").lower()
                return it.get(k, 0)
            ids = range(len(self.items))
            dirs = sorted((i for i in ids if self.items[i]["is_dir"]), key=key, reverse=self.sort_rev)
            fls = sorted((i for i in ids if not self.items[i]["is_dir"]), key=key, reverse=self.sort_rev)
            return dirs + fls

        def sort_by(self, col):
            key = {"#0": "name"}.get(col, col)
            if key == self.sort_key:
                self.sort_rev = not self.sort_rev
            else:
                self.sort_key, self.sort_rev = key, False
            self._rebuild()

        def _rebuild(self, select=None):
            t = self.tree
            sel_iid = None
            t.delete(*t.get_children())
            in_arc = self.mode == "archive"
            t.configure(displaycolumns=("size", "csize", "ratio", "method", "mtime") if in_arc
                        else ("size", "mtime"))
            for col, (title, _w, _a) in self.cols_meta.items():
                arrow = ""
                if (col == "#0" and self.sort_key == "name") or col == self.sort_key:
                    arrow = " ▼" if self.sort_rev else " ▲"
                t.heading(col, text=title + arrow, command=lambda c=col: self.sort_by(c))
            if self.cwd != "" or in_arc:
                t.insert("", "end", iid="up", text="..", image=self.icons["folder"])
            for i in self._sorted_ids():
                it = self.items[i]
                icon = self.icons["folder" if it["is_dir"] else ("archive" if it.get("archive") else "file")]
                size = fmt_num(it["size"]) if (it["size"] or not it["is_dir"] or in_arc) else ""
                if self.cwd == "" and not in_arc:
                    size = ""
                vals = (size,
                        fmt_num(it["csize"]) if in_arc and (it["csize"] or not it["is_dir"]) else "",
                        "%.1f %%" % it["ratio"] if in_arc and it["size"] else "",
                        it.get("method", ""),
                        fmt_date(it["mtime"]) if it["mtime"] else "")
                t.insert("", "end", iid=str(i), text=it["name"], image=icon, values=vals)
                if select and it["name"] == select:
                    sel_iid = str(i)
            if sel_iid:
                t.selection_set(sel_iid)
                t.focus(sel_iid)
                t.see(sel_iid)
            self._update_addr()
            self.on_select()

        def _update_addr(self):
            if self.mode == "archive":
                tail = self.arc_prefix.replace("/", os.sep)
                self.addr.set(self.arc_path + (os.sep + tail if tail else ""))
            else:
                self.addr.set(self.cwd)

        def _selected(self):
            return [self.items[int(i)] for i in self.tree.selection() if i != "up"]

        def select_all(self):
            self.tree.selection_set([i for i in self.tree.get_children() if i != "up"])

        def on_select(self, _e=None):
            sel = self._selected()
            if sel:
                size = sum(it["size"] for it in sel)
                self.st_left.set("%d objek terpilih" % len(sel) +
                                 ("    %s byte" % fmt_num(size) if size else ""))
            else:
                self.st_left.set("%d objek" % len(self.items))
            if self.mode == "archive":
                files = [e for e in self.arc_entries if e["etype"] == 0]
                tot = sum(e["size"] for e in files)
                self.st_right.set("Arsip %s  ·  %d file  ·  %s" % (APP_NAME, len(files), fmt_size(tot)))
            else:
                self.st_right.set("")
            in_arc = self.mode == "archive"
            one_arc = self.mode == "fs" and len(sel) == 1 and bool(sel[0].get("archive"))
            self.tb["add"].set_enabled(self.mode == "fs" and bool(sel) and self.cwd != "")
            self.tb["extract"].set_enabled(in_arc or one_arc)
            self.tb["test"].set_enabled(in_arc or one_arc)

        def on_dbl(self, e):
            iid = self.tree.identify_row(e.y)
            if iid:
                self._open_iid(iid)

        def _open_iid(self, iid):
            if not iid:
                return
            if iid == "up":
                self.go_up()
                return
            it = self.items[int(iid)]
            if self.mode == "archive":
                if it["is_dir"]:
                    self.arc_prefix = it["path"]
                    self._load_archive_level()
                    self._rebuild()
                else:
                    self.cmd_extract()
            elif it["is_dir"]:
                self.navigate(it["path"])
            elif it.get("archive"):
                self.open_archive(it["path"])
            elif sys.platform.startswith("win"):
                try:
                    os.startfile(it["path"])
                except OSError as e:
                    messagebox.showerror("Tidak bisa membuka file", str(e))

        def on_context(self, e):
            iid = self.tree.identify_row(e.y)
            if iid and iid not in self.tree.selection():
                self.tree.selection_set(iid)
            self.ctx.tk_popup(e.x_root, e.y_root)

        # ---------------- perintah ----------------
        def cmd_open_archive(self):
            p = filedialog.askopenfilename(
                title="Buka arsip", initialdir=self.cwd or None,
                filetypes=[("Arsip EvArch", "*.kres *.huff *.rle"), ("Semua file", "*.*")])
            if p:
                self.open_archive(p)

        def cmd_open_folder(self):
            p = filedialog.askdirectory(title="Buka folder", initialdir=self.cwd or None)
            if p:
                self.navigate(p)

        def cmd_about(self):
            messagebox.showinfo(
                "Tentang %s" % APP_NAME,
                "%s 1.0\n\nKompresor file & folder buatan sendiri.\n"
                "Metode: RLE, Huffman, LZ77, LZ77+Huffman -\n"
                "dipilih otomatis yang paling kecil untuk tiap blok data.\n\n"
                "Format arsip: %s" % (APP_NAME, ARC_EXT))

        def _guard(self):
            if self.busy:
                return False
            return True

        def cmd_add(self):
            if not self._guard():
                return
            if self.mode != "fs" or self.cwd == "":
                messagebox.showinfo("Tambah ke arsip", "Buka folder biasa dulu, lalu pilih file/folder yang mau dikompres.")
                return
            sel = self._selected()
            if not sel:
                messagebox.showinfo("Tambah ke arsip", "Pilih file atau folder yang mau dikompres dulu.")
                return
            sources = [it["path"] for it in sel]
            base = (os.path.basename(sources[0]) if len(sources) == 1
                    else os.path.basename(self.cwd.rstrip("\\/")) or "arsip")
            default = os.path.join(self.cwd, base + ARC_EXT)
            res = AddDialog(self, default, len(sources)).show()
            if not res:
                return
            dst, verify = res
            self._start("compress", self._job_compress, sources, dst, verify)

        def _job_compress(self, sources, dst, verify):
            res = compress(sources, dst, progress=self._prog, cancel=self.cancel_ev)
            res["verified"] = False
            if verify:
                self.q.put(("phase", "Memverifikasi (CRC32)…"))
                try:
                    decompress(dst, None, progress=self._prog, cancel=self.cancel_ev)
                    res["verified"] = True
                except Cancelled:
                    pass
                except KresError as e:
                    raise KresError("Verifikasi gagal: %s" % e)
            return res

        def _target_archive(self):
            """Arsip yang dimaksud perintah Ekstrak/Tes: arsip yang terbuka atau arsip terpilih."""
            if self.mode == "archive":
                return self.arc_path
            sel = self._selected()
            if len(sel) == 1 and sel[0].get("archive"):
                return sel[0]["path"]
            return None

        def cmd_extract(self):
            if not self._guard():
                return
            arc = self._target_archive()
            if not arc:
                messagebox.showinfo("Ekstrak", "Buka arsip (.kres) atau pilih satu arsip dulu.")
                return
            prefixes = None
            if self.mode == "archive":
                sel = self._selected()
                prefixes = [it["path"] for it in sel] or None
            res = ExtractDialog(self, os.path.dirname(arc), len(prefixes) if prefixes else 0).show()
            if not res:
                return
            out_dir, overwrite = res
            try:
                entries = (self.arc_entries if self.mode == "archive" else list_archive(arc)["entries"])
                conflicts = [] if overwrite else find_conflicts(entries, out_dir, prefixes)
            except Exception as e:
                messagebox.showerror("Arsip tidak bisa dibaca", str(e))
                return
            if conflicts and not messagebox.askyesno(
                    "Timpa file?", "%d file sudah ada di folder tujuan (contoh: %s).\n\nTimpa semuanya?"
                    % (len(conflicts), conflicts[0])):
                return
            self._start("extract", self._job_extract, arc, out_dir, prefixes)

        def _job_extract(self, arc, out_dir, prefixes):
            return decompress(arc, out_dir, progress=self._prog, cancel=self.cancel_ev, select=prefixes)

        def cmd_test(self):
            if not self._guard():
                return
            arc = self._target_archive()
            if not arc:
                messagebox.showinfo("Tes arsip", "Buka arsip (.kres) atau pilih satu arsip dulu.")
                return
            self._start("test", self._job_test, arc)

        def _job_test(self, arc):
            return decompress(arc, None, progress=self._prog, cancel=self.cancel_ev)

        def cmd_info(self):
            arc = self._target_archive()
            if arc:
                try:
                    entries = (self.arc_entries if self.mode == "archive" else list_archive(arc)["entries"])
                except Exception as e:
                    messagebox.showerror("Arsip tidak bisa dibaca", str(e))
                    return
                files = [e for e in entries if e["etype"] == 0]
                orig = sum(e["size"] for e in files)
                comp = os.path.getsize(arc)
                tally = {}
                for e in files:
                    for name in e["method"].split(" / "):
                        if name:
                            tally[name.split(" +")[0]] = tally.get(name.split(" +")[0], 0) + 1
                messagebox.showinfo("Info arsip", "%s\n\nJumlah file: %d\nUkuran asli: %s\nUkuran arsip: %s\n"
                                    "Rasio kompresi: %.2f %%\nMetode dipakai: %s" % (
                                        arc, len(files), fmt_size(orig), fmt_size(comp),
                                        ratio_saved(orig, comp), ", ".join(sorted(tally)) or "-"))
                return
            sel = self._selected()
            if not sel:
                messagebox.showinfo("Info", "%d objek di lokasi ini." % len(self.items))
                return
            nf = sum(1 for it in sel if not it["is_dir"])
            messagebox.showinfo("Info", "%d item terpilih (%d file, %d folder)\nUkuran file: %s" % (
                len(sel), nf, len(sel) - nf, fmt_size(sum(it["size"] for it in sel))))

        def reveal(self, path):
            try:
                if sys.platform.startswith("win"):
                    if os.path.isfile(path):
                        subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])
                    else:
                        os.startfile(path)
                elif sys.platform == "darwin":
                    subprocess.Popen(["open", "-R", path] if os.path.isfile(path) else ["open", path])
                else:
                    subprocess.Popen(["xdg-open", os.path.dirname(path) if os.path.isfile(path) else path])
            except Exception as e:
                messagebox.showerror("Gagal membuka lokasi", str(e))

        # ---------------- pekerjaan di thread ----------------
        def _start(self, kind, fn, *args):
            if self.busy:
                return
            self.busy = True
            self.job_kind = kind
            self.cancel_ev.clear()
            self.dlg = ProgressDialog(self, self.TITLES[kind], kind)

            def work():
                try:
                    self.q.put(("done", fn(*args)))
                except Cancelled:
                    self.q.put(("cancel", None))
                except Exception as e:
                    self.q.put(("error", "%s" % e))
            threading.Thread(target=work, daemon=True).start()

        def on_cancel(self):
            self.cancel_ev.set()
            if self.dlg:
                self.dlg.file_var.set("Membatalkan…")

        def _prog(self, done, total, name, other=0):
            now = time.monotonic()
            if now - self._last_prog >= 0.05 or done >= total:
                self._last_prog = now
                self.q.put(("prog", done, total, name, other))

        def _end_job(self):
            self.busy = False
            if self.dlg:
                self.dlg.close()
                self.dlg = None

        def _poll(self):
            try:
                while True:
                    msg = self.q.get_nowait()
                    kind = msg[0]
                    if kind == "prog":
                        if self.dlg:
                            self.dlg.update_prog(*msg[1:])
                    elif kind == "phase":
                        if self.dlg:
                            self.dlg.set_phase(msg[1])
                    elif kind == "done":
                        job, res = self.job_kind, msg[1]
                        self._end_job()
                        self._finish(job, res)
                    elif kind == "cancel":
                        self._end_job()
                        self.st_left.set("Dibatalkan. File hasil yang belum selesai dihapus.")
                    elif kind == "error":
                        self._end_job()
                        messagebox.showerror("Terjadi kesalahan", msg[1])
            except queue.Empty:
                pass
            if self.dlg:
                self.dlg.tick()
            self.after(50, self._poll)

        # ---------------- hasil ----------------
        def _finish(self, kind, res):
            orig, comp, secs = res["orig_total"], res["comp_total"], res["secs"]
            if kind == "compress":
                headline = "Kompresi selesai" + (" - hasil terverifikasi CRC32" if res.get("verified") else "")
                cards = [("Ukuran asli", fmt_size(orig), "%s byte" % fmt_num(orig)),
                         ("Ukuran hasil", fmt_size(comp), "%s byte" % fmt_num(comp)),
                         ("Rasio kompresi", "%.2f %%" % ratio_saved(orig, comp),
                          "hasil = %.1f%% dari asli" % (comp / orig * 100) if orig else ""),
                         ("Waktu kompresi", fmt_time(secs), "Metode: " + (_method_label(res["tally"]) or "-"))]
                title, open_path = "Hasil kompresi", res["dst"]
                if self.mode == "fs" and os.path.abspath(os.path.dirname(res["dst"])) == os.path.abspath(self.cwd):
                    self.navigate(self.cwd, select=os.path.basename(res["dst"]))
            else:
                fcomp = res["files_comp"]
                if kind == "extract":
                    headline = "Ekstraksi selesai - semua CRC32 cocok"
                    title, open_path = "Hasil ekstraksi", res["out_dir"]
                    cap2, cap4 = "Ukuran hasil ekstrak", "Waktu dekompresi"
                else:
                    headline = "Tidak ada kesalahan - semua CRC32 cocok"
                    title, open_path = "Hasil tes arsip", None
                    cap2, cap4 = "Ukuran data", "Waktu tes"
                cards = [("Ukuran arsip", fmt_size(comp), "%s byte" % fmt_num(comp)),
                         (cap2, fmt_size(orig), "%s byte" % fmt_num(orig)),
                         ("Rasio kompresi", "%.2f %%" % ratio_saved(orig, fcomp),
                          "%d file" % len(res["files"])),
                         (cap4, fmt_time(secs), "Metode: " + (_method_label(res["tally"]) or "-"))]
                if kind == "extract" and self.mode == "fs" and os.path.abspath(res["out_dir"]) == os.path.abspath(self.cwd):
                    self.navigate(self.cwd)
            ResultDialog(self, title, headline, cards, res["files"], open_path)


# ----------------------------------------------------------------------------
# Tes mandiri (python evarch.py --selftest)
# ----------------------------------------------------------------------------
def selftest():
    import tempfile
    import random
    import shutil
    rnd = random.Random(7)
    text = b"Halo dunia, ini contoh teks yang cukup berulang. " * 4000
    words = [b"kompresi", b"arsip", b"algoritma", b"huffman", b"evarch", b"data", b"file", b"blok", b"folder"]
    prose = b" ".join(rnd.choice(words) for _ in range(60000))
    samples = {
        "kosong.bin": b"",
        "satu.bin": b"A",
        "nol.bin": bytes(300000),
        "teks.txt": text,
        "prosa.txt": prose,
        "acak.bin": rnd.randbytes(150000),
        "campuran.bin": (bytes(70000) + rnd.randbytes(30000) + text[:100000] +
                         b"\xff" * 5000 + rnd.randbytes(700000) + text[:200000] + bytes(200000)),
    }
    tmp = tempfile.mkdtemp(prefix="evarch_test_")
    ok_all = True

    def check(label, cond):
        nonlocal ok_all
        ok_all &= bool(cond)
        print("  %-62s %s" % (label, "OK" if cond else "GAGAL"))

    try:
        src = os.path.join(tmp, "proyek")
        os.makedirs(os.path.join(src, "sub", "dalam"))
        os.makedirs(os.path.join(src, "folder kosong"))
        for name, data in samples.items():
            with open(os.path.join(src, name), "wb") as f:
                f.write(data)
        with open(os.path.join(src, "sub", "dalam", "berkas é ü 日本.txt"), "wb") as f:
            f.write(text[:5000])

        def tree(root):
            res = {}
            for dp, dn, fn in os.walk(root):
                for d in dn:
                    res[os.path.relpath(os.path.join(dp, d), root)] = None
                for fl in fn:
                    with open(os.path.join(dp, fl), "rb") as f:
                        res[os.path.relpath(os.path.join(dp, fl), root)] = f.read()
            return res

        print("%-14s %12s %12s %9s %8s  %-22s %s" % ("sumber", "asli", "hasil", "rasio", "waktu", "metode", "tes"))
        targets = [os.path.join(src, n) for n in samples] + [src]
        for t in targets:
            dst = os.path.join(tmp, "out_" + os.path.basename(t) + ARC_EXT)
            r = compress(t, dst)
            outd = os.path.join(tmp, "ext_" + os.path.basename(t))
            os.makedirs(outd)
            d = decompress(dst, outd)
            if os.path.isdir(t):
                same = tree(t) == tree(os.path.join(outd, os.path.basename(t)))
            else:
                with open(t, "rb") as a, open(os.path.join(outd, os.path.basename(t)), "rb") as b:
                    same = a.read() == b.read()
            ok_all &= same
            print("%-14s %12d %12d %8.2f%% %7.2fs  %-22s %s" % (
                os.path.basename(t)[:14], r["orig_total"], r["comp_total"],
                ratio_saved(r["orig_total"], r["comp_total"]), r["secs"],
                _method_label(r["tally"])[:22], "OK" if same else "GAGAL"))
        print()

        # pemilih otomatis harus <= tiap metode tunggal
        for name in ("teks.txt", "prosa.txt", "nol.bin", "acak.bin"):
            data = samples[name][:BLOCK_SIZE]
            m, p = encode_best(data)
            single = {M_RLE: len(rle_encode(data)), M_HUFF: len(huff_encode(data)),
                      M_LZ: len(lz_encode(data)), M_LZH: len(lzh_pack(lz_encode(data)))}
            check("auto (%s) <= semua metode tunggal: %s" % (name, METHOD_NAMES[m]),
                  min(len(p), len(data)) <= min(single.values()))
            check("   dekode blok %s identik" % name,
                  (data if m == M_RAW else DECODERS[m](p, len(data))) == data)

        # banyak sumber + ekstrak sebagian + tes
        multi = os.path.join(tmp, "multi.kres")
        compress([os.path.join(src, "teks.txt"), os.path.join(src, "sub")], multi)
        info = list_archive(multi)
        names = [e["arc"] for e in info["entries"]]
        check("banyak sumber: daftar isi benar", names[0] == "teks.txt" and "sub/dalam" in names)
        part = os.path.join(tmp, "sebagian")
        os.makedirs(part)
        r = decompress(multi, part, select=["sub/dalam"])
        check("ekstrak sebagian hanya mengambil yang dipilih",
              os.path.exists(os.path.join(part, "sub", "dalam", "berkas é ü 日本.txt"))
              and not os.path.exists(os.path.join(part, "teks.txt")))
        check("tes arsip (tanpa tulis file) lulus", decompress(multi, None)["mode"] == "test")
        check("deteksi konflik file yang sudah ada",
              find_conflicts(info["entries"], part, ["sub/dalam"]) == ["sub/dalam/berkas é ü 日本.txt"])

        # arsip rusak harus terdeteksi
        dst = os.path.join(tmp, "rusak.kres")
        compress(os.path.join(src, "prosa.txt"), dst)
        raw = bytearray(open(dst, "rb").read())
        raw[len(raw) // 2] ^= 0x55
        open(dst, "wb").write(raw)
        try:
            decompress(dst, os.path.join(tmp, "x"))
            check("deteksi arsip rusak", False)
        except (KresError, OSError):
            check("deteksi arsip rusak", True)
        check("file hasil rusak tidak ditinggalkan", not os.path.exists(os.path.join(tmp, "x", "prosa.txt")))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("\nSEMUA TES LULUS" if ok_all else "\nADA TES GAGAL")
    return ok_all


def main():
    if "--selftest" in sys.argv:
        sys.exit(0 if selftest() else 1)
    if tk is None:
        print("Tkinter tidak ditemukan. Di Windows, install Python dari python.org "
              "(centang 'tcl/tk and IDLE').")
        sys.exit(1)
    try:                                        # UI tajam di layar HiDPI Windows
        from ctypes import windll
        windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass
    App().mainloop()


if __name__ == "__main__":
    main()
