# Font Cache Export

在 Windows 上找出本机缓存里可以直接读取的 TrueType 字体，并将选中的文件按原字节导出为 `.ttf`。

## 双击使用

1. 在 [下载页](https://github.com/zhangerdong20030514/font-cache-export/releases/latest) 的 Assets 区域下载 **FontCacheExport.exe**。这是 Windows x64 单文件程序，无需安装 Python。
2. 双击后等待字体列表出现。若要找特定字体，可以输入中文名搜索。找不到时点 **选择文件夹…**，选择实际缓存所在的文件夹。
3. 点中想要的字体，点 **导出选中…**，再选择桌面或其他目标文件夹。按住 Ctrl 可以多选。**导出全部结果…** 会导出当前搜索结果。
4. 点 **打开导出目录** 查看 TTF。扫描和导出在后台运行，可用 **取消任务** 停止，已完成的副本会保留。

列表按源文件显示。导出时按字体内部名称命名，用完整 SHA-256 判断内容是否一致。两份文件字节相同会复用同一个副本；名字相同但内容不同会保留两份，后者文件名附带一段摘要。缓存文件名无需解密。

[面向初学者的代码、缓存变动与重名说明](使用与原理.md)

## 使用 Python 脚本

命令行版本需要 Python 3.11 或更高版本，仅依赖标准库。它允许你明确指定输出文件名。

用普通用户权限打开 PowerShell，在脚本所在目录执行：

```powershell
python .\font_cache_export.py
```

工具在当前用户的 `%APPDATA%\hellofont\f\zy` 中列出可识别的字体名称和完整路径。它会检查无扩展名和隐藏文件，也支持用 `--source "目录路径"` 指定其他本地目录。如果客户端改变缓存结构，请以实际目录为准。

复制列表中目标文件的完整路径，填入下一条命令。输出目录须已存在：

```powershell
$out = Join-Path ([Environment]::GetFolderPath('DesktopDirectory')) '导出字体.ttf'
python .\font_cache_export.py --source "C:\示例\缓存\字体文件" --output "$out"
```

工具识别含 TrueType 字形轮廓的独立 SFNT 文件，导出时检查字体表的边界和校验和，并显示副本的 SHA-256。重复导出相同内容会报告已有相同副本。输出位置有其他内容时保留原文件。源文件只读，脚本离线运行。支持的输入不含字体集合、CFF、网页字体封装和加密资源。

## 从源码构建 EXE

在 Windows x64 项目目录里运行以下命令。构建此版本使用带 Tcl/Tk 的 CPython 3.14.2 和 PyInstaller 6.22.3，产物位于 `dist/FontCacheExport.exe`。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install pyinstaller==6.22.3
.\.venv\Scripts\python.exe -m PyInstaller --noconfirm --onefile --windowed --noupx --name FontCacheExport font_cache_gui.py
```

## 许可

项目代码采用 MIT 许可证。仓库仅提供代码与说明。请对你有权复制、导出的字体使用本工具。字体的使用、修改、嵌入及分发范围以相应权利人授予的许可为准。本项目与字由及字体权利人无隶属关系。
