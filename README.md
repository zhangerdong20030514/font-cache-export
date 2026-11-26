# Font Cache Export

在 Windows 上列出字由本机缓存中的 TrueType 字体，将选定的一份按原字节复制为 `.ttf`。使用 Python 3.11 或更高版本，仅依赖标准库。

## 使用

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

## 许可

项目代码采用 MIT 许可证。仓库仅提供代码与说明。请对你有权复制、导出的字体使用本工具。字体的使用、修改、嵌入及分发范围以相应权利人授予的许可为准。本项目与字由及字体权利人无隶属关系。
