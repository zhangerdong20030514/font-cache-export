"""Assemble native Intel/Apple-Silicon Finder apps using verified runtime archives."""
import argparse
import hashlib
import os
from pathlib import Path, PurePosixPath
import plistlib
import shutil
import stat
import subprocess
import tarfile
import tempfile
import urllib.request
import zipfile


PROJECT = Path(__file__).resolve().parents[1]
TAG = "20261124"
PYTHON_VERSION = "3.13.18"
BUILD_SOURCE = "https://codeload.github.com/astral-sh/python-build-standalone/tar.gz/refs/tags/" + TAG
SOURCE_SHA = "681b8cbee298230348ff774c20dab36e6d849c8974be0bda5c3df8677bf52488"
TARGETS = {
    "arm64": ("aarch64", "11.0", "296f0903cccda15a5c9d3d8393cd2204718aeffd9b095a00f812d75c7b1c0967"),
    "x86_64": ("x86_64", "10.15", "bb16e167ec9e38368118ce3e43ba2c7852fea2cdba16e1852555a8997747f78a"),
}


def verified_file(cache, url, filename, sha):
    path = cache / filename
    if not path.exists():
        with tempfile.NamedTemporaryFile(dir=cache, delete=False) as f:
            staging = Path(f.name)
        try:
            with urllib.request.urlopen(url, timeout=90) as response, staging.open("wb") as f:
                shutil.copyfileobj(response, f, 1024 * 1024)
            if hashlib.sha256(staging.read_bytes()).hexdigest() != sha:
                raise ValueError(f"Download checksum mismatch for {filename}")
            staging.replace(path)
        finally:
            staging.unlink(missing_ok=True)
    if hashlib.sha256(path.read_bytes()).hexdigest() != sha:
        raise ValueError(f"Runtime cache checksum mismatch for {filename}")
    return path


def copy_member(tar, member, destination):
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tar.extractfile(member) as src, destination.open("wb") as out:
        shutil.copyfileobj(src, out, 1024 * 1024)
    destination.chmod(member.mode & 0o777)


def unpack_runtime(archive, target):
    executables = set()
    with tarfile.open(archive, "r:gz") as tar:
        for member in tar:
            path = PurePosixPath(member.name)
            if path.is_absolute() or ".." in path.parts or path.parts[:1] != ("python",):
                raise ValueError(f"Unexpected runtime path: {path}")
            rel = PurePosixPath(*path.parts[1:])
            if rel != PurePosixPath("bin/python3.13") and rel.parts[:1] != ("lib",):
                continue
            if any(x in rel.parts for x in ("pkgconfig", "site-packages", "ensurepip", "__pycache__")):
                continue
            if member.isdir():
                continue
            if not member.isreg():
                raise ValueError(f"Unexpected link or non-file in required runtime: {path}")
            destination = target.joinpath(*rel.parts)
            copy_member(tar, member, destination)
            if member.mode & 0o111:
                executables.add(destination)
    return executables


def copy_notices(source_archive, target):
    target.mkdir(parents=True, exist_ok=True)
    with tarfile.open(source_archive, "r:gz") as tar:
        for member in tar:
            p = PurePosixPath(member.name)
            if member.isreg() and len(p.parts) == 2 and p.name.startswith("LICENSE"):
                copy_member(tar, member, target / p.name)
    if not all((target / x).is_file() for x in ("LICENSE", "LICENSE.cpython.txt", "LICENSE.tcl.txt")):
        raise ValueError("Upstream license files missing")


def zip_bundle(bundle, executables, destination):
    # Set POSIX modes explicitly even when the assembler runs on Windows.
    stage = destination.with_suffix(".zip.tmp")
    try:
        with zipfile.ZipFile(stage, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as out:
            for path in [bundle, *sorted(bundle.rglob("*"))]:
                is_dir = path.is_dir()
                name = path.relative_to(bundle.parent).as_posix() + ("/" if is_dir else "")
                info = zipfile.ZipInfo(name, date_time=(2026, 11, 24, 0, 0, 0))
                info.create_system = 3
                kind = stat.S_IFDIR if is_dir else stat.S_IFREG
                mode = 0o755 if is_dir or path in executables else 0o644
                info.external_attr = ((kind | mode) << 16) | (0x10 if is_dir else 0)
                info.compress_type = zipfile.ZIP_DEFLATED
                if is_dir:
                    out.writestr(info, b"")
                else:
                    with path.open("rb") as src, out.open(info, "w") as dst:
                        shutil.copyfileobj(src, dst, 1024 * 1024)
        with zipfile.ZipFile(stage) as check:
            if check.testzip() is not None:
                raise ValueError("ZIP integrity check failed")
        stage.replace(destination)
    finally:
        stage.unlink(missing_ok=True)


def build(args):
    arch, minimum, sha = TARGETS[args.arch]
    args.cache.mkdir(parents=True, exist_ok=True)
    args.dist.mkdir(parents=True, exist_ok=True)
    cache, dist = args.cache.resolve(), args.dist.resolve()
    upstream = f"cpython-{PYTHON_VERSION}%2B{TAG}-{arch}-apple-darwin-install_only_stripped.tar.gz"
    url = f"https://github.com/astral-sh/python-build-standalone/releases/download/{TAG}/{upstream}"
    runtime = verified_file(cache, url, f"python-macos-{arch}.tar.gz", sha)
    licenses = verified_file(cache, BUILD_SOURCE, f"python-build-standalone-{TAG}-source.tar.gz", SOURCE_SHA)
    with tempfile.TemporaryDirectory(prefix=f"mac-{args.arch}-", dir=cache) as temp:
        bundle = Path(temp) / "FontCacheExport.app"
        contents = bundle / "Contents"
        resources = contents / "Resources"
        app = resources / "app"
        app.mkdir(parents=True)
        for leaf in ("font_cache_export.py", "font_cache_gui.py"):
            shutil.copyfile(PROJECT / leaf, app / leaf)
        shutil.copyfile(PROJECT / "packaging/macos_entry.py", app / "main.py")
        shutil.copyfile(PROJECT / "LICENSE", resources / "LICENSE.txt")
        copy_notices(licenses, resources / "ThirdPartyLicenses")
        executables = unpack_runtime(runtime, resources / "runtime")
        entry = contents / "MacOS/FontCacheExport"
        entry.parent.mkdir()
        target = f"{arch}-macos.{minimum}"
        subprocess.run([args.zig, "cc", "-target", target, "-Os", "-g0", "-Wl,-headerpad,0x1000",
                        str(PROJECT / "packaging/macos_launcher.c"), "-o", str(entry)], check=True)
        # Some cross compilers produce a companion build/debug file. It is not app content.
        for companion in entry.parent.iterdir():
            if companion != entry:
                raise ValueError(f"Unexpected compiler output: {companion}")
        executables.add(entry)
        info = dict(CFBundleExecutable="FontCacheExport", CFBundleIdentifier="io.github.zhangerdong20030514.fontcacheexport",
                    CFBundleName="Font Cache Export", CFBundleDisplayName="本地字体导出",
                    CFBundlePackageType="APPL", CFBundleDevelopmentRegion="zh_CN", CFBundleInfoDictionaryVersion="6.0",
                    CFBundleShortVersionString="1.1.0", CFBundleVersion="110", LSMinimumSystemVersion=minimum,
                    NSHighResolutionCapable=True)
        (contents / "Info.plist").write_bytes(plistlib.dumps(info))
        subprocess.run([args.rcodesign, "sign", str(bundle)], check=True)
        archive = dist / f"FontCacheExport-macOS-{args.arch}.zip"
        zip_bundle(bundle, executables, archive)
        print(f"{archive.name} {archive.stat().st_size:,} bytes  SHA-256 {hashlib.sha256(archive.read_bytes()).hexdigest()}")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--arch", choices=TARGETS, required=True)
    cli.add_argument("--zig", default="zig")
    cli.add_argument("--rcodesign", default="rcodesign")
    cli.add_argument("--cache", type=Path, default=PROJECT / "build/mac-cache")
    cli.add_argument("--dist", type=Path, default=PROJECT / "dist")
    build(cli.parse_args())
