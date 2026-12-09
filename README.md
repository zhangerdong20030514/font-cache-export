# 字由字体导出工具（HelloFont）

Font Cache Export 可在 Windows 和 macOS 上从字由的本地缓存提取 TrueType 字体。选中要导出的字体后，工具会按字体名称批量保存为 `.ttf` 文件，并自动跳过内容相同的副本。

[项目主页与下载指南](https://zhangerdong20030514.github.io/font-cache-export/)

## 下载哪个文件

从 [Releases 下载页](https://github.com/zhangerdong20030514/font-cache-export/releases/latest) 的 Assets 中选一份。四个包都内置运行环境。

| 电脑 | 下载文件 |
|---|---|
| Windows，64 位 Intel / AMD | `FontCacheExport-windows-x64.exe` |
| Windows，32 位 x86 | `FontCacheExport-windows-x86.exe` |
| Mac，“关于本机”显示 Apple M 系列芯片 | `FontCacheExport-macOS-arm64.zip` |
| Mac，“关于本机”显示 Intel 处理器 | `FontCacheExport-macOS-x86_64.zip` |

Windows 可在“设置 → 系统 → 系统信息”中查看系统类型。Mac 解压 ZIP 后双击其中的 **FontCacheExport.app**。GitHub 自动附带的 Source code 压缩包供查看或开发源码。两类桌面系统的字由客户端可见[字由官方下载页](https://www.hellofont.cn/download)。

## 双击使用

1. 打开程序，等待字体列表出现。若要找特定字体，可以输入中文名搜索。找不到时点 **选择文件夹…**，选择实际缓存所在的文件夹。
2. 点中字体，点 **导出选中…**，再选择一个来源目录以外的文件夹。Windows 可按住 Ctrl 多选，Mac 可用 Command。**导出全部结果…** 会导出当前搜索结果。
3. 点 **打开导出目录**，用资源管理器或访达查看 TTF。扫描和导出在后台运行，可用 **取消任务** 停止，已完成的副本会保留。

列表按源文件显示。导出时按字体内部名称命名，用完整 SHA-256 判断内容是否一致。两份文件字节相同会复用同一个副本；名字相同但内容不同会保留两份，后者文件名附带一段摘要。缓存文件名无需解密。

[面向初学者的代码、缓存变动与重名说明](使用与原理.md)

## 使用 Python 脚本

命令行版本需要 Python 3.11 或更高版本，仅依赖标准库。它允许你明确指定输出文件名。

用普通用户权限打开 PowerShell，在脚本所在目录执行：

```powershell
python .\font_cache_export.py
```

Windows 默认查找当前用户的 `%APPDATA%\hellofont\f\zy`。Mac 会在 `~/Library/Application Support` 下检查 `hellofont`、`HelloFont` 或 `字由` 的 `f/zy` 子目录，找不到时尝试现存的应用目录。这些是 Mac 候选路径，实际版本可能采用其他位置。通过 `--source "目录路径"` 或图形界面的文件夹选择器可指定真实来源。扫描包含隐藏和无扩展名文件。

复制列表中目标文件的完整路径，填入下一条命令。输出目录须已存在：

```powershell
$out = Join-Path ([Environment]::GetFolderPath('DesktopDirectory')) '导出字体.ttf'
python .\font_cache_export.py --source "C:\示例\缓存\字体文件" --output "$out"
```

工具识别含 TrueType 字形轮廓的独立 SFNT 文件，导出时检查字体表的边界和校验和，并显示副本的 SHA-256。重复导出相同内容会报告已有相同副本。输出位置有其他内容时保留原文件。源文件只读，脚本离线运行。支持的输入不含字体集合、CFF、网页字体封装和加密资源。

## 从源码构建 Windows EXE

使用与目标架构相同、带 Tcl/Tk 的 Windows CPython 3.14.2 和 PyInstaller 6.22.3。以下是 64 位 Python 的示例，产物在 `dist`。使用真正的 32 位 Python 重复同样的过程，将输出名改为 `FontCacheExport-windows-x86` 即可构建 x86 版。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install pyinstaller==6.22.3
.\.venv\Scripts\python.exe -m PyInstaller --noconfirm --onefile --windowed --noupx --name FontCacheExport-windows-x64 font_cache_gui.py
```

## 从源码构建 macOS 应用

构建脚本使用 Zig 0.15.2 编译原生启动器，使用 apple-codesign 0.29.0 的 `rcodesign` 做 ad-hoc 完整性签名。两个工具放到 PATH，或分别用 `--zig`、`--rcodesign` 指定路径。脚本校验固定版本 [python-build-standalone](https://github.com/astral-sh/python-build-standalone/releases/tag/20261124) 运行时的 SHA-256，将对应架构的 CPython 3.13.18 和 Cocoa 版 Tcl/Tk 随应用打包。程序运行时只访问本地文件。

```text
python packaging/build_macos.py --arch arm64
python packaging/build_macos.py --arch x86_64
python packaging/verify_macos.py dist/FontCacheExport-macOS-arm64.zip --arch arm64
python packaging/verify_macos.py dist/FontCacheExport-macOS-x86_64.zip --arch x86_64
```

Mac 构建目标下限为 Apple 芯片 macOS 11、Intel macOS 10.15。此版在 Windows 上交叉打包，已逐个检查压缩包、原生架构、动态库依赖、签名哈希、执行权限和内置界面代码。尚未在真实 Mac 上启动，也未用真实 Mac 字由缓存端到端验证。没有 Apple Developer ID 签名或公证，系统可能提示无法验证开发者。

## 许可

项目代码采用 MIT 许可证。仓库仅提供代码与说明。请对你有权复制、导出的字体使用本工具。字体的使用、修改、嵌入及分发范围以相应权利人授予的许可为准。本项目与字由及字体权利人无隶属关系。
