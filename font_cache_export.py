"""List locally readable TrueType files and copy a selected file byte for byte."""
import argparse
import hashlib
import os
from pathlib import Path
import shutil
import stat
import struct
import sys
import tempfile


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
    names = []
    records = read_at(stream, start + 6, 12 * n)
    for platform, enc, lang, field, length, offset in struct.iter_unpack(">6H", records):
        if strings + offset + length > nlen:
            raise InvalidFont("字体名称越界。")
        if field not in (1, 16) or not (platform == 0 or (platform == 3 and enc in (0, 1, 10))):
            continue
        raw = read_at(stream, start + strings + offset, length)
        value = "".join(c for c in raw.decode("utf-16-be", errors="replace") if c.isprintable()).strip()
        if value:
            names.append((lang != 0x0804, field != 16, value))
    readable = list(dict.fromkeys(value for _, _, value in sorted(names)))
    return " / ".join(readable) or "（无可识别的字体名）", tables


def word_sum(data):
    padded = data + b"\0" * (-len(data) % 4)
    return sum(v for v, in struct.iter_unpack(">I", padded)) & 0xffffffff


def export_file(source, output):
    if output.suffix.lower() != ".ttf":
        raise ValueError("输出文件名须以 .ttf 结尾。")
    with tempfile.TemporaryDirectory(dir=output.parent, prefix=".font-copy-") as temp:
        staged = Path(temp, "copy")
        with source.open("rb") as src, staged.open("xb") as dst:
            inspect_font(src)
            src.seek(0)
            shutil.copyfileobj(src, dst, length=1024 * 1024)
        with staged.open("rb") as check:
            family, tables = inspect_font(check)
            for tag, (pos, length, expected) in tables.items():
                data = read_at(check, pos, length)
                if tag == b"head":
                    data = data[:8] + bytes(4) + data[12:]
                if word_sum(data) != expected:
                    raise InvalidFont("字体表校验失败。")
        with staged.open("rb") as f:
            digest = hashlib.file_digest(f, "sha256").hexdigest()
        try:
            if os.name == "nt":
                os.rename(staged, output)  # On Windows rename fails if output already exists.
            else:
                os.link(staged, output)
            result = "已导出"
        except FileExistsError:
            with output.open("rb") as previous:
                if hashlib.file_digest(previous, "sha256").hexdigest() != digest:
                    raise ValueError("目标已有不同文件，请使用新的文件名。") from None
            result = "已存在相同副本"
        print(f"{result}：{family}\n{output.absolute()}\nSHA-256  {digest}")


def regular_entry(path):
    info = path.lstat()
    return not (stat.S_ISLNK(info.st_mode) or
                getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def list_fonts(root):
    def report(error):
        print(f"跳过：{error}", file=sys.stderr)

    found = 0
    for parent, dirs, files in os.walk(root, onerror=report):
        allowed = []
        for name in sorted(dirs):
            try:
                if regular_entry(Path(parent, name)):
                    allowed.append(name)
            except OSError as exc:
                report(exc)
        dirs[:] = allowed
        for name in sorted(files):
            path = Path(parent, name)
            try:
                if not regular_entry(path) or not path.is_file():
                    continue
                with path.open("rb") as f:
                    family, _ = inspect_font(f)
                print(f"{family}\n  {path.absolute()}")
                found += 1
            except InvalidFont:
                continue
            except OSError as exc:
                report(exc)
    print(f"共发现 {found} 个候选文件。")


def main():
    parser = argparse.ArgumentParser(description="列出本机缓存中的独立 TTF，或复制一个选定字体。")
    parser.add_argument("--source", type=Path, help="字体文件或待列出的目录，默认是字由字体缓存目录")
    parser.add_argument("--output", type=Path, help="导出文件的完整路径，要求 --source 指向单个文件")
    args = parser.parse_args()
    source = args.source
    if source is None:
        appdata = os.environ.get("APPDATA")
        if not appdata:
            parser.error("当前环境没有 APPDATA，请指定 --source。")
        source = Path(appdata, "hellofont", "f", "zy")
    try:
        if not regular_entry(source):
            raise ValueError("请直接指定实际目录或文件。")
        if args.output is not None:
            if not source.is_file():
                raise ValueError("导出时请通过 --source 指定单个文件。")
            if source.resolve() == args.output.resolve():
                raise ValueError("请将副本写到与源文件不同的位置。")
            if os.environ.get("APPDATA"):
                cache = Path(os.environ["APPDATA"], "hellofont", "f", "zy").resolve()
                if args.output.resolve().is_relative_to(cache):
                    raise ValueError("请选择字由缓存目录以外的输出位置。")
            export_file(source, args.output)
        elif source.is_dir():
            list_fonts(source)
        else:
            with source.open("rb") as f:
                print(inspect_font(f)[0])
        return 0
    except (ValueError, OSError) as error:
        print(f"错误：{error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
