#!/usr/bin/env python3
# Ubisoft's Scimitar .forge archives (Assassin's Creed The Ezio Collection on the Switch: Assassin's Creed II's 26 DataNX*.forge files in the RomFS, 6.5 GB, forge version 31;
# Brotherhood's 29 in its add-on, 9.7 GB, forge version 25, the same layout).
# Layout, all little-endian, as read here:
#   header      'scimitar\0', i32 version, u64 where the archive header is
#   archive     i32 file count, i32 ?, i64 ?, i64 -1, i32 files per table (5,000), i32 ?, u64 where the first table header is
#   table       i32 file count, i32 ?, u64 index offset, i64 next table header (-1: the last), i32 first and last file number, u64 name table, u64 ?
#   index       one 16-byte entry per file {u64 offset, u32 file id, u32 length}
#   file        'FILEDATA', its name (NUL-terminated), padding to DATA (0x1bc), then two compressed sections: the file's table of contents, then its data
#   section     u64 magic 0x1004FA9957FBAA33, u16 version (1), u8 codec (6 or 4), u16 largest chunk, u16 largest stored chunk, u16 chunk count, then per chunk
#               {u16 length, u16 stored length}, then per chunk {u32 Adler-32 (starting at 0, not 1) of the stored bytes, the stored bytes}. A chunk whose two
#               lengths are equal is stored as it is, the others are Oodle streams, decoded by the caller's decoder (oodle(stored, length)): codec 6 Leviathan
#               (8C 0C, Assassin's Creed II), codec 4 Mermaid (8C 0A, Brotherhood).
# A file with no section at DATA (the archive's GlobalMetaFile, 0xcf bytes) holds nothing to read.
# The game's shaders sit in the data sections of the material files: each control section (0x880 bytes) directly followed by its code area (shader_split.py scimitar_jobs, scimitar_shaders).
# Usage: scimitar.py <file.forge> lists the files (offset, length, file id, name).
import struct, sys, os, zlib
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '../../tools'))
from romfs import open

SIG = b'scimitar\0'
SECTION = struct.pack('<Q', 0x1004FA9957FBAA33)
DATA = 0x1bc          # a file's first section, from its entry's offset
OODLE_CODEC = 6
OODLE_CODECS = {4: 'Mermaid', OODLE_CODEC: 'Leviathan'}   # the codec byte of a section whose chunks are Oodle streams (each stream names its own decoder)
ENTRY = 16
TABLES = 64           # more chained tables than any archive could need: a loop in the chain stops here


def is_forge(path):
    """The file is a Scimitar archive: its first bytes"""
    try:
        with open(path, 'rb') as f: return f.read(len(SIG)) == SIG
    except (OSError, ValueError):
        return False


def files(path):
    """The archive's files → [(name, offset, length, file id)], in index order. ValueError for a layout this does not read"""
    with open(path, 'rb') as f:
        head = f.read(0x40)
        if head[:len(SIG)] != SIG: raise ValueError('no scimitar header')
        f.seek(0, 2); end = f.tell()

        def at(off, n):
            if not 0 <= off <= end - n: raise ValueError(f'{n} bytes at {off:#x} are past the end ({end:#x})')
            f.seek(off); return f.read(n)

        _, arch = struct.unpack_from('<iQ', head, len(SIG))
        nfiles, _, _, _, _, _, table = struct.unpack('<iiqqiiQ', at(arch, 0x28))
        if nfiles < 0: raise ValueError(f'file count {nfiles}')
        out = []
        for _ in range(TABLES):
            n, _, index, nxt, _, _, _, _ = struct.unpack('<iiQqiiQQ', at(table, 0x30))
            if n < 0: raise ValueError(f'table at {table:#x}: file count {n}')
            b = at(index, ENTRY * n)
            for i in range(n):
                off, fid, size = struct.unpack_from('<QII', b, ENTRY * i)
                if off + DATA > end: raise ValueError(f'file {len(out)} at {off:#x} is past the end ({end:#x})')
                name = at(off, DATA)[8:DATA].split(b'\0')[0].decode('latin1') if at(off, 8) == b'FILEDATA' else ''
                out.append((name, off, size, fid))
            if nxt == -1: break
            table = nxt
        else: raise ValueError(f'more than {TABLES} chained tables')
        if len(out) != nfiles: raise ValueError(f'{len(out)} files in the tables, the header says {nfiles}')
        return out


def section(d, o, end, oodle, where):
    """The section at d[o:] (not past end) → (its bytes, where it ends). ValueError for a codec this does not read, a chunk past end or one whose checksum differs"""
    if d[o:o + 8] != SECTION: raise ValueError(f'{where}: no section at {o:#x}')
    if o + 17 > end: raise ValueError(f'{where}: the section header at {o:#x} runs past the file')
    _, codec, _, _, n = struct.unpack_from('<HBHHH', d, o + 8)
    sizes = [struct.unpack_from('<HH', d, o + 17 + 4 * i) for i in range(n)]
    p, out = o + 17 + 4 * n, []
    for k, (size, stored) in enumerate(sizes):
        if p + 4 + stored > end: raise ValueError(f'{where}: chunk {k} of the section at {o:#x} runs past the file')
        want, chunk = struct.unpack_from('<I', d, p)[0], d[p + 4:p + 4 + stored]
        if zlib.adler32(chunk, 0) != want: raise ValueError(f'{where}: chunk {k} of the section at {o:#x} fails its checksum')
        if size == stored: out.append(chunk)
        elif codec in OODLE_CODECS: out.append(oodle(chunk, size))
        else: raise ValueError(f'{where}: codec {codec} (only {sorted(OODLE_CODECS)}, Oodle, are known)')
        p += 4 + stored
    return b''.join(out), p


def read(d, entry, oodle):
    """A file's two sections, decoded, joined (d: the archive's bytes, entry: one of files()); b'' for a file with no section. ValueError as section"""
    name, off, size, _ = entry
    o, end = off + DATA, min(off + DATA + size, len(d))
    if d[o:o + 8] != SECTION: return b''
    toc, o = section(d, o, end, oodle, name)
    data, _ = section(d, o, end, oodle, name)
    return toc + data


if __name__ == '__main__':
    if len(sys.argv) != 2: sys.exit('usage: scimitar.py <file.forge>')
    for name, off, size, fid in files(sys.argv[1]): print(f'{off:#012x} {size:#010x} {fid:#010x} {name}')
