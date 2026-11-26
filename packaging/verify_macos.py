"""Inspect a packaged Mac app without executing its code. Run native smoke tests separately."""
import argparse
import hashlib
import math
import plistlib
import posixpath
import stat
import struct
import zipfile
from pathlib import Path

APP = "FontCacheExport.app/Contents/"
RUNTIME = APP + "Resources/runtime/"
MAIN = APP + "MacOS/FontCacheExport"
PYTHON = RUNTIME + "bin/python3.13"
TARGETS = {"arm64": (0x0100000c, 0x0b0000), "x86_64": (0x01000007, 0x0a0f00)}


def check_directories(binary, sig_off, sig_len, special):
    sig = binary[sig_off:sig_off+sig_len]
    magic, length, count = struct.unpack_from(">III", sig)
    assert magic == 0xfade0cc0 and length <= len(sig)
    checked = 0
    for slot, start in struct.iter_unpack(">II", sig[12:12+8*count]):
        if slot not in (0, 0x1000, 0x1001, 0x1002, 0x1003, 0x1004):
            continue
        cd = sig[start:]
        ident, cdlen, ver, flags, hashes, _, n_special, pages, limit = struct.unpack_from(">9I", cd)
        assert ident == 0xfade0c02 and flags & 2 and cdlen <= len(cd)
        size, kind, _, exponent = struct.unpack_from(">4B", cd, 36)
        algo = {1:"sha1", 2:"sha256", 3:"sha256", 4:"sha384"}[kind]
        if not limit and ver >= 0x20300:
            limit = struct.unpack_from(">Q", cd, 56)[0]
        page = 1 << exponent if exponent else limit
        assert limit == sig_off and pages == math.ceil(limit/page)
        for i in range(pages):
            real = hashlib.new(algo, binary[i*page:min((i+1)*page,limit)]).digest()[:size]
            assert cd[hashes+i*size:hashes+(i+1)*size] == real, ("Mach-O page signature", i)
        for i, data in special.items():
            assert n_special >= i
            real = hashlib.new(algo, data).digest()[:size]
            end = hashes - (i-1)*size
            assert cd[end-size:end] == real, ("Bundle signature slot",i)
        checked += 1
    assert checked


def commands(binary, cpu, oldest):
    header = struct.unpack_from("<8I", binary)
    assert header[0] == 0xfeedfacf and header[1] == cpu
    pos = 32
    deps, search = [], []
    sig = version = None
    for _ in range(header[4]):
        cmd, n = struct.unpack_from("<II", binary, pos)
        assert n >= 8 and pos+n <= 32 + header[5]
        if cmd in (0xc, 0x80000018, 0x8000001f, 0x80000023, 0x8000001c):
            at = struct.unpack_from("<I", binary, pos+8)[0]
            text = binary[pos+at:pos+n].split(b"\0")[0].decode()
            (search if cmd == 0x8000001c else deps).append(text)
        elif cmd == 0x32:
            platform, version = struct.unpack_from("<II", binary, pos+8)
            assert platform == 1
        elif cmd == 0x24:
            version = struct.unpack_from("<I", binary, pos+8)[0]
        elif cmd == 0x1d:
            sig = struct.unpack_from("<II", binary, pos+8)
        pos += n
    assert pos == 32+header[5] and sig and version and version <= oldest, (sig, version, oldest)
    return deps, search, sig


def verify(path, arch):
    cpu, oldest = TARGETS[arch]
    repo = Path(__file__).resolve().parents[1]
    with zipfile.ZipFile(path) as z:
        files = {i.filename:i for i in z.infolist() if not i.is_dir()}
        assert len(files) == sum(not i.is_dir() for i in z.infolist())
        assert z.testzip() is None
        assert all(p.startswith(APP) and ".." not in p.split("/") and "\\" not in p for p in files)
        assert not any(p.lower().endswith((".ttf",".otf",".ttc")) for p in files)
        plist = z.read(APP+"Info.plist")
        metadata = plistlib.loads(plist)
        assert metadata["CFBundleExecutable"] == "FontCacheExport" and metadata["CFBundlePackageType"] == "APPL"
        assert metadata["LSMinimumSystemVersion"] == {"arm64":"11.0","x86_64":"10.15"}[arch]
        # Git checkouts may use CRLF on Windows and LF on macOS.
        def source_text(data):
            return data.replace(b"\r\n", b"\n")
        for f in ("font_cache_export.py","font_cache_gui.py"):
            assert source_text(z.read(APP+"Resources/app/"+f)) == source_text((repo/f).read_bytes())
        assert source_text(z.read(APP+"Resources/app/main.py")) == source_text((repo/"packaging/macos_entry.py").read_bytes())
        for f in (MAIN, PYTHON):
            mode=files[f].external_attr >> 16
            assert files[f].create_system == 3 and stat.S_ISREG(mode) and mode & 0o111
        for f in ("lib/python3.13/encodings/__init__.py", "lib/python3.13/tkinter/__init__.py",
                  "lib/tcl9.0/init.tcl","lib/tk9.0/tk.tcl"):
            assert RUNTIME + f in files
        resources = z.read(APP+"_CodeSignature/CodeResources")
        resource_map = plistlib.loads(resources)["files2"]
        for f, hashes in resource_map.items():
            assert "\\" not in f and APP+f in files, ("Unresolved sealed resource",f)
            if "hash2" in hashes:
                assert hashlib.sha256(z.read(APP+f)).digest() == hashes["hash2"], f
        assert all(("Resources/app/"+f) in resource_map for f in ("font_cache_export.py","font_cache_gui.py","main.py"))
        native_files = []
        for f in files:
            with z.open(f) as stream:
                if stream.read(4) != b"\xcf\xfa\xed\xfe":
                    continue
            data = z.read(f)
            deps, search, sig = commands(data, cpu, oldest)
            check_directories(data, *sig, {1:plist,3:resources} if f==MAIN else {})
            if f in (MAIN, PYTHON):
                assert struct.unpack_from("<I", data, 12)[0] == 2  # MH_EXECUTE
            if f==MAIN:
                for suffix in (b"Resources/runtime/bin/python3.13",b"Resources/app/main.py",b"Resources/runtime/lib/tcl9.0",b"Resources/runtime/lib/tk9.0"):
                    assert suffix in data
            exe_dir = posixpath.dirname(MAIN if f == MAIN else PYTHON)
            def resolve(s):
                return posixpath.normpath(s.replace("@loader_path",posixpath.dirname(f)).replace("@executable_path",exe_dir))
            for dep in deps:
                if dep.startswith(("/usr/lib/","/System/Library/")):
                    continue
                if dep.startswith("@rpath/"):
                    possible = [posixpath.normpath(resolve(base)+"/"+dep[7:]) for base in search]
                else:
                    possible = [resolve(dep)]
                assert any(p in files for p in possible), ("Unresolved Mach-O dependency",f,dep,possible)
            native_files.append(f)
        assert MAIN in native_files and PYTHON in native_files
        assert any("/_tkinter." in f for f in native_files)
        print(f"{path.name}: {arch}, {len(native_files)} native binaries, {len(resource_map)} sealed resources; "
              "Mach-O dependencies, code pages, permissions, plist, Tk data, bundled source and ZIP CRC verified.")


if __name__ == "__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("zip",type=Path)
    p.add_argument("--arch",choices=TARGETS,required=True)
    a=p.parse_args()
    verify(a.zip,a.arch)
