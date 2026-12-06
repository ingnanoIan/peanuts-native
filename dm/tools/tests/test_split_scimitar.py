#!/usr/bin/env python3
"""dm/gfx/tools/scimitar.py, the Scimitar .forge archive reader: a small archive written here from the format's rules (see scimitar.py's header) lists its files and gives each
file's two sections back, stored chunks as they are and Oodle chunks through the decoder the caller passes; a chunk whose Adler-32 differs, an unknown codec, a section cut short
and a broken index are refused; and the shader_split.py forge branch (scimitar_jobs, scan_file) finds a control section followed by its code area in a decoded file and labels it
/<forge>/<file name>#SCIM@<offset>. No game data: the Oodle stream is a block stored whole (0xCC, the decoder type, the bytes), as unoodle's and drp.py's tests write by hand."""
import atexit, os, shutil, struct, sys, tempfile, unittest, zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / 'dm' / 'gfx' / 'tools'))
import scimitar

# shader_split takes DM_GAME at its import (its GAME profile): a profile of the test's own (two empty rows), the environment put back as it was (test_drp.py does the same)
_PROFILE = Path(tempfile.mkdtemp(prefix='scimitar-split-profile-'))
atexit.register(shutil.rmtree, _PROFILE, ignore_errors=True)
(_PROFILE / 'testforge').mkdir()
(_PROFILE / 'testforge' / 'game.tsv').write_text('shader_groups\t\nshader_note\t\n')
_SAVED = {k: os.environ.pop(k, None) for k in ('DM_GAME', 'DM_GAMES_DIR')}
os.environ['DM_GAMES_DIR'], os.environ['DM_GAME'] = str(_PROFILE), 'testforge'
import shader_split
for k, v in _SAVED.items():
    if v is None: os.environ.pop(k, None)
    else: os.environ[k] = v

ARCH, TABLE = 0x40, 0x80   # where the test archive puts its archive header and its table header
LEVIATHAN = 12


def oodl(body):   # an Oodle stream of one block stored whole (decoder type 12 = Leviathan): what the test's decoder passes through
    return bytes([0xCC, LEVIATHAN]) + body


def decode(comp, n):   # the test's Oodle decoder: a stored block passes its bytes through, and refuses everything else
    if comp[:2] != oodl(b'')[:2] or len(comp) - 2 != n: raise ValueError('the test decoder refuses this stream')
    return bytes(comp[2:])


def section(chunks, codec=scimitar.OODLE_CODEC):
    """A section of the given chunks: (bytes, oodle) each, stored as they are or as a stored Oodle block; each with its Adler-32 (from 0) of the stored bytes"""
    stored = [oodl(b) if packed else b for b, packed in chunks]
    head = scimitar.SECTION + struct.pack('<HBHHH', 1, codec, 0x8000, 0x8000, len(chunks))
    head += b''.join(struct.pack('<HH', len(b), len(s)) for (b, _), s in zip(chunks, stored))
    return head + b''.join(struct.pack('<I', zlib.adler32(s, 0)) + s for s in stored)


def filedata(name, toc, data):
    """A file: 'FILEDATA', its name, padding to the first section, its two sections → (bytes, the index's length: what follows the padding)"""
    head = (b'FILEDATA' + name.encode() + b'\0').ljust(scimitar.DATA, b'\0')
    return head + toc + data, len(toc) + len(data)


def forge(files, version=31):
    """An archive of the given files (name, bytes, length): the header, one table, the index after the table header, the files 16-byte aligned after it"""
    n = len(files)
    index = TABLE + 0x30
    at = (index + 16 * n + 15) & ~15
    body, entries = b'', []
    for i, (name, blob, size) in enumerate(files):
        entries.append(struct.pack('<QII', at + len(body), 0x1000 + i, size))
        body += blob + b'\0' * (-len(blob) & 15)
    d = bytearray(at)
    d[:len(scimitar.SIG)] = scimitar.SIG
    struct.pack_into('<iQ', d, len(scimitar.SIG), version, ARCH)
    struct.pack_into('<iiqqiiQ', d, ARCH, n, 1, 0, -1, 5000, 1, TABLE)
    struct.pack_into('<iiQqiiQQ', d, TABLE, n, 1, index, -1, 0, 4999, 0, 0)
    d[index:index + 16 * n] = b''.join(entries)
    return bytes(d) + body


def shader():
    """A vertex shader as Assassin's Creed II's material files hold it: its 0x880-byte control section (its own length at +0x20, the code area's at +0x704), the code area
    (the graphics magic and a vertex program header) right after it → (control, code)"""
    nctl, ncode = 0x880, 0x80
    ctl = bytearray(nctl)
    ctl[:4] = shader_split.CTL_MAGIC
    struct.pack_into('<I', ctl, 0x20, nctl)
    struct.pack_into('<I', ctl, 0x704, ncode)
    code = bytearray(ncode)
    code[:4] = shader_split.GFX_MAGIC
    struct.pack_into('<I', code, 0x30, 0x00000061)   # SPH word 0: version 3, shader type 1 (vertex), as sph_stage reads it
    return bytes(ctl), bytes(code)


def write(d):
    p = _PROFILE / 'DataNX_Test.forge'; p.write_bytes(d); return p


class Scimitar(unittest.TestCase):
    def test_roundtrip(self):
        """The files come back in index order with their names, offsets and lengths, and each file's sections decode to their bytes, a stored chunk and an Oodle chunk alike;
        a file with no section (the GlobalMetaFile kind) reads as nothing"""
        a = (b'toc of a', bytes(range(256)) * 300)
        blob_a, size_a = filedata('Material_A', section([(a[0], False)]), section([(a[1][:0x8000], True), (a[1][0x8000:], False)]))
        blob_m = (b'FILEDATA' + b'GlobalMetaFile\0').ljust(0xcf, b'\0')
        d = forge([('GlobalMetaFile', blob_m, len(blob_m)), ('Material_A', blob_a, size_a)])
        p = write(d)
        self.assertTrue(scimitar.is_forge(p))
        ents = scimitar.files(p)
        self.assertEqual([(e[0], e[2], e[3]) for e in ents], [('GlobalMetaFile', len(blob_m), 0x1000), ('Material_A', size_a, 0x1001)])
        self.assertEqual(scimitar.read(d, ents[0], decode), b'')
        self.assertEqual(scimitar.read(d, ents[1], decode), a[0] + a[1])

    def test_mermaid_codec(self):
        """Brotherhood's forges (version 25) mark their Oodle sections codec 4 (Mermaid streams) where Assassin's Creed II's have 6 (Leviathan): both decode through the caller's decoder"""
        body = bytes(range(200)) * 10
        blob, size = filedata('Material_B', section([(b'toc', False)], codec=4), section([(body, True)], codec=4))
        d = forge([('Material_B', blob, size)], version=25)
        self.assertEqual(scimitar.read(d, scimitar.files(write(d))[0], decode), b'toc' + body)

    def test_refuses(self):
        """A chunk whose stored bytes no longer match its Adler-32, a codec other than Oodle's, a section cut inside its last chunk and an index past the end are all ValueError"""
        good = section([(b'x' * 100, True)])
        flipped = bytearray(good); flipped[-1] ^= 0xFF
        cases = {
            'checksum': bytes(flipped),
            'codec': section([(b'x' * 100, True)], codec=1),
        }
        for why, data in cases.items():
            with self.subTest(case=why):
                blob, size = filedata('M', section([(b't', False)]), data)
                d = forge([('M', blob, size)])
                self.assertRaises(ValueError, scimitar.read, d, scimitar.files(write(d))[0], decode)
        blob, size = filedata('M', section([(b't', False)]), good)
        d = forge([('M', blob, size)])
        e = scimitar.files(write(d))[0]
        self.assertRaises(ValueError, scimitar.read, d[:e[1] + scimitar.DATA + size - 10], e, decode)   # the archive cut inside the data section's chunk
        broken = bytearray(d); struct.pack_into('<Q', broken, TABLE + 8, len(d) + 0x100)   # the index offset past the end
        self.assertRaises(ValueError, scimitar.files, write(bytes(broken)))
        self.assertFalse(scimitar.is_forge(write(b'not a forge')))

    def test_split(self):
        """The split's forge branch: scimitar_jobs finds the archive by its first bytes, scan_file decodes its file (the shader in an Oodle chunk, as the game's are) and returns
        the shader under its key with the label /<forge>/<file name>#SCIM@<offset>, a vertex program of one stage"""
        ctl, code = shader()
        pad = b'\x55' * 0x30   # the shader record's own header before the control section, as in the game's files
        blob, size = filedata('AC2_Test_Material', section([(b'toc', False)]), section([(pad + ctl + code, True)]))
        p = write(forge([('AC2_Test_Material', blob, size)]))
        rel = 'AC2/DataNX_Test.forge'
        old = shader_split.oodle
        shader_split.oodle = decode   # the split's Oodle decoder stands in: this stream is a stored block, as the game's decoder would read it
        try:
            jobs, paths = shader_split.scimitar_jobs([(str(p), rel)])
            self.assertEqual(paths, {str(p)})
            self.assertEqual(len(jobs), 1)
            res = shader_split.scan_file(jobs[0])
        finally:
            shader_split.oodle = old
        key = shader_split.skey(ctl, code)
        where = f'/{rel}/AC2_Test_Material#SCIM@{len(b"toc") + len(pad):#x}'
        self.assertEqual(res[0], rel)
        self.assertEqual(list(res[1]), [key])
        self.assertEqual(res[1][key][:4], (where, 'vs', ctl, code))


if __name__ == '__main__':
    unittest.main()
