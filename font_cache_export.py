"""List locally readable TrueType files and copy a selected file byte for byte."""
import argparse
from array import array
from contextlib import contextmanager
import hashlib
import os
from pathlib import Path
import re
import stat
import struct
import sys
import tempfile
import unicodedata

BLOCK = 1024 * 1024
UNNAMED = "未命名字体"
REGULAR = {"regular", "normal", "roman", "常规", "常規", "标准", "標準", "正常"}


class InvalidFont(ValueError):
    pass


def read_at(stream, offset, length):
    stream.seek(offset)
    data = stream.read(length)
    if len(data) != length:
        raise InvalidFont("文件不完整。")
    return data


def inspect_font(stream):
    size = os.fstat(stream.fileno()).st_size
    signature, count = struct.unpack(">4sH", read_at(stream, 0, 6))
    if signature != b"\x00\x01\x00\x00" or not count:
        raise InvalidFont("不是支持的独立 TrueType 文件。")
    directory = read_at(stream, 12, count * 16)
    tables = {}
    for tag, checksum, pos, length in struct.iter_unpack(">4sIII", directory):
        if tag in tables or pos < 12 + len(directory) or pos % 4 or pos + length > size:
            raise InvalidFont("字体表目录无效。")
        tables[tag] = (pos, length, checksum)
    spans = sorted((pos, pos + length) for pos, length, _ in tables.values() if length)
    if any(end > next_start for (_, end), (next_start, _) in zip(spans, spans[1:])):
        raise InvalidFont("字体表重叠。")
    if not {b"head", b"maxp", b"glyf", b"loca", b"cmap", b"name"} <= tables.keys():
        raise InvalidFont("缺少 TrueType 字形或名称表。")
    head, hlen, _ = tables[b"head"]
    if hlen < 54 or read_at(stream, head + 12, 4) != bytes.fromhex("5F0F3CF5"):
        raise InvalidFont("head 表无效。")
    start, nlen, _ = tables[b"name"]
    if nlen < 6:
        raise InvalidFont("name 表不完整。")
    fmt, n, strings = struct.unpack(">HHH", read_at(stream, start, 6))
    if fmt not in (0, 1) or not 6 + 12 * n <= strings <= nlen:
        raise InvalidFont("name 表目录无效。")
    by_locale = {}
    records = read_at(stream, start + 6, 12 * n)
    for platform, enc, lang, field, length, offset in struct.iter_unpack(">6H", records):
        if strings + offset + length > nlen:
            raise InvalidFont("字体名称越界。")
        if field not in (1, 2, 16, 17) or not (platform == 0 or (platform == 3 and enc in (0, 1, 10))):
            continue
        raw = read_at(stream, start + strings + offset, length)
        value = "".join(c for c in raw.decode("utf-16-be", errors="replace") if c.isprintable()).strip()
        if value:
            by_locale.setdefault((platform, enc, lang), {}).setdefault(field, value)
    names = []
    for (_, _, lang), fields in by_locale.items():
        family = fields.get(16) or fields.get(1)
        if not family:
            continue
        style = fields.get(17) or fields.get(2) or ""
        if style and style.casefold() not in REGULAR and not family.casefold().endswith(style.casefold()):
            family += " " + style
        rank = (lang != 0x0804, lang & 0x3ff != 4, lang != 0x0409, 16 not in fields)
        names.append((rank, family))
    return list(dict.fromkeys(name for _, name in sorted(names))) or [UNNAMED], tables


def verify_tables(stream, tables):
    for tag, (pos, length, expected) in tables.items():
        stream.seek(pos)
        remaining = length
        total = 0
        while remaining:
            data = stream.read(min(BLOCK, remaining))
            if len(data) != min(BLOCK, remaining):
                raise InvalidFont("字体表不完整。")
            if tag == b"head" and remaining == length:
                data = data[:8] + bytes(4) + data[12:]
            remaining -= len(data)
            words = array("I")
            words.frombytes(data + bytes(-len(data) % 4))
            if sys.byteorder == "little":
                words.byteswap()
            total = (total + sum(words)) & 0xffffffff
        if total != expected:
            raise InvalidFont("字体表校验失败。")


def application_folders():
    if sys.platform == "darwin":
        support = Path.home() / "Library" / "Application Support"
        return [support / name for name in ("hellofont", "HelloFont", "字由")]
    if os.environ.get("APPDATA"):
        return [Path(os.environ["APPDATA"], "hellofont")]
    return []


def default_source():
    roots = application_folders()
    candidates = [root / "f" / "zy" for root in roots] + roots
    return next((p for p in candidates if p.is_dir()), None)


def check_destination(directory):
    for root in application_folders():
        cache = (root / "f" / "zy").resolve()
        if directory.resolve().is_relative_to(cache):
            raise ValueError("请选择字由缓存目录以外的输出位置。")


@contextmanager
def checked_copy(source, directory):
    check_destination(directory)
    if not regular_entry(source) or not source.is_file():
        raise ValueError("请选择实际的字体文件。")
    with tempfile.TemporaryDirectory(dir=directory, prefix=".font-copy-") as temp:
        staged = Path(temp, "copy")
        digest = hashlib.sha256()
        with source.open("rb") as src, staged.open("xb") as dst:
            inspect_font(src)
            src.seek(0)
            while block := src.read(BLOCK):
                digest.update(block)
                dst.write(block)
        with staged.open("rb") as check:
            names, tables = inspect_font(check)
            verify_tables(check, tables)
        yield staged, digest.hexdigest(), names


def file_digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def move_exclusive(staged, output):
    if os.name == "nt":
        return os.rename(staged, output)  # Windows refuses to overwrite an existing file.
    if sys.platform == "darwin":
        import ctypes
        import errno
        # Darwin's exclusive rename also works on volumes without hard links.
        rename = ctypes.CDLL(None, use_errno=True).renamex_np
        rename.argtypes = (ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint)
        rename.restype = ctypes.c_int
        if rename(os.fsencode(staged), os.fsencode(output), 0x00000004) == 0:
            return
        code = ctypes.get_errno()
        if code not in (errno.ENOTSUP, errno.ENOSYS, errno.EINVAL):
            raise OSError(code, os.strerror(code), str(output))
    os.link(staged, output)


def publish(staged, output, digest):
    try:
        move_exclusive(staged, output)
        return True
    except FileExistsError:
        if regular_entry(output) and output.is_file() and file_digest(output) == digest:
            return False
        raise


def export_file(source, output):
    if output.suffix.lower() != ".ttf":
        raise ValueError("输出文件名须以 .ttf 结尾。")
    if source.resolve() == output.resolve():
        raise ValueError("请将副本写到与源文件不同的位置。")
    with checked_copy(source, output.parent) as (staged, digest, names):
        try:
            created = publish(staged, output, digest)
        except FileExistsError:
            raise ValueError("目标已有不同文件，请使用新的文件名。") from None
        result = "已导出" if created else "已存在相同副本"
        print(f"{result}：{' / '.join(names)}\n{output.absolute()}\nSHA-256  {digest}")


def safe_name(name):
    stem = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", unicodedata.normalize("NFC", name))
    # Count UTF-16 units, including supplementary characters, and leave room for a hash.
    stem = stem.encode("utf-16-le")[:220].decode("utf-16-le", errors="ignore").strip(" .")
    if sys.platform == "darwin":
        stem = stem.encode("utf-8")[:172].decode("utf-8", errors="ignore").rstrip(" .")
    device = stem.partition(".")[0].rstrip(" ").upper()
    if re.fullmatch(r"CON|PRN|AUX|NUL|CLOCK\$|CONIN\$|CONOUT\$|(?:COM|LPT)[0-9¹²³]", device):
        stem = "_" + stem
    return stem or UNNAMED


def output_names(stem, digest):
    yield stem + ".ttf"
    for length in (12, 24, 64):
        yield f"{stem}-{digest[:length]}.ttf"
    n = 2
    while True:
        yield f"{stem}-{digest}-{n}.ttf"
        n += 1


def export_named(source, output_dir, digest_cache):
    """Copy a validated TTF, deduplicating by full SHA-256 for this destination."""
    source = Path(source)
    directory = Path(output_dir).resolve()
    check_destination(directory)
    if not regular_entry(source) or not source.is_file():
        raise ValueError("请选择实际的字体文件。")
    if digest_cache:
        digest = file_digest(source)
        previous = digest_cache.get((directory, digest))
        if previous and previous.is_file() and regular_entry(previous) and file_digest(previous) == digest:
            return previous, False
    with checked_copy(source, directory) as (staged, digest, names):
        for filename in output_names(safe_name(names[0]), digest):
            output = directory / filename
            if output == source.resolve():
                raise ValueError("请选择与源文件不同的导出位置。")
            try:
                created = publish(staged, output, digest)
            except FileExistsError:
                continue
            digest_cache[(directory, digest)] = output
            return output, created


def regular_entry(path):
    info = path.lstat()
    return not (stat.S_ISLNK(info.st_mode) or
                getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0))


def iter_fonts(root, on_error=None, cancelled=None):
    """Yield (path, localized names) without hashing or loading glyphs during discovery."""
    root = Path(root)
    if not regular_entry(root) or not root.is_dir():
        raise ValueError("请选择实际的字体目录。")
    for parent, dirs, files in os.walk(root, onerror=on_error):
        allowed = []
        for name in sorted(dirs):
            if cancelled and cancelled():
                return
            try:
                if regular_entry(Path(parent, name)):
                    allowed.append(name)
            except OSError as exc:
                if on_error:
                    on_error(exc)
        dirs[:] = allowed
        for name in sorted(files):
            if cancelled and cancelled():
                return
            path = Path(parent, name)
            try:
                if not regular_entry(path) or not path.is_file():
                    continue
                with path.open("rb") as f:
                    names, _ = inspect_font(f)
                yield path, names
            except InvalidFont:
                continue
            except OSError as exc:
                if on_error:
                    on_error(exc)


def list_fonts(root):
    def report(error):
        print(f"跳过：{error}", file=sys.stderr)

    found = 0
    for path, names in iter_fonts(root, on_error=report):
        print(f"{' / '.join(names)}\n  {path.absolute()}")
        found += 1
    print(f"共发现 {found} 个候选文件。")


def main():
    parser = argparse.ArgumentParser(description="列出本机缓存中的独立 TTF，或复制一个选定字体。")
    parser.add_argument("--source", type=Path, help="字体文件或待列出的目录，默认是字由字体缓存目录")
    parser.add_argument("--output", type=Path, help="导出文件的完整路径，要求 --source 指向单个文件")
    args = parser.parse_args()
    source = args.source
    if source is None:
        source = default_source()
        if source is None:
            parser.error("未在常用位置找到字由数据目录，请用 --source 指定实际目录。")
    try:
        if not regular_entry(source):
            raise ValueError("请直接指定实际目录或文件。")
        if args.output is not None:
            if not source.is_file():
                raise ValueError("导出时请通过 --source 指定单个文件。")
            export_file(source, args.output)
        elif source.is_dir():
            list_fonts(source)
        else:
            with source.open("rb") as f:
                print(" / ".join(inspect_font(f)[0]))
        return 0
    except (ValueError, OSError) as error:
        print(f"错误：{error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
