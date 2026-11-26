"""Windows and macOS desktop interface for the local TrueType cache exporter."""
import os
from pathlib import Path
from queue import Empty, Queue
import subprocess
import sys
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import font_cache_export as core


def default_source():
    return core.default_source()


def scan_worker(source, cancel, events):
    batch = []
    posted = time.monotonic()
    try:
        for path, names in core.iter_fonts(source, on_error=lambda e: events.put(("error", str(e))),
                                           cancelled=cancel.is_set):
            batch.append((path, names))
            if len(batch) >= 48 or time.monotonic() - posted >= 0.12:
                events.put(("rows", batch))
                batch = []
                posted = time.monotonic()
    except Exception as exc:
        events.put(("error", str(exc)))
    finally:
        if batch:
            events.put(("rows", batch))
        events.put(("finished", ("扫描", cancel.is_set())))


def export_worker(paths, directory, cancel, events):
    cache = {}
    created = reused = failed = 0
    try:
        for index, path in enumerate(paths, 1):
            if cancel.is_set():
                break
            try:
                _, is_new = core.export_named(path, directory, cache)
                if is_new:
                    created += 1
                else:
                    reused += 1
            except (OSError, ValueError) as exc:
                failed += 1
                events.put(("error", f"{path}\n{exc}"))
            events.put(("progress", (index, created, reused, failed)))
    except Exception as exc:
        events.put(("error", str(exc)))
    finally:
        events.put(("finished", ("导出", cancel.is_set())))


class FontExporter:
    def __init__(self, root):
        self.root = root
        root.title("本地字体导出")
        scale = root.winfo_fpixels("1i") / 96
        width = min(round(860 * scale), root.winfo_screenwidth() - 48)
        height = min(round(530 * scale), root.winfo_screenheight() - 80)
        root.geometry(f"{width}x{height}")
        root.minsize(min(width, round(650 * scale)), min(height, round(380 * scale)))
        self.source = default_source()
        self.known_cache = next((p / "f" / "zy" for p in core.application_folders()
                                 if p / "f" / "zy" == self.source), None)
        self.automatic_source = True
        self.destination = None
        self.events = Queue()
        self.job = None
        self.cancel = threading.Event()
        self.closing = False
        self.rows = []
        self.visible = []
        self.errors = []
        self.error_count = 0
        self.last_counts = (0, 0, 0, 0)
        self.filter_after = None
        self.render_after = None
        self.rendered = 0
        self.term = ""
        self.source_text = tk.StringVar(value=str(self.source or "尚未找到字由缓存，请选择文件夹"))
        self.search = tk.StringVar()
        self.status = tk.StringVar(value="选择缓存文件夹后即可查看字体。")
        self.count = tk.StringVar()

        pane = ttk.Frame(root, padding=14)
        pane.pack(fill="both", expand=True)
        pane.columnconfigure(1, weight=1)
        pane.rowconfigure(2, weight=1)
        ttk.Label(pane, text="来源文件夹").grid(row=0, column=0, sticky="w", padx=(0, 8))
        ttk.Entry(pane, textvariable=self.source_text, state="readonly").grid(row=0, column=1, sticky="ew")
        self.choose = ttk.Button(pane, text="选择文件夹…", command=self.choose_source)
        self.choose.grid(row=0, column=2, padx=(8, 0))
        self.rescan = ttk.Button(pane, text="重新扫描", command=self.start_scan)
        self.rescan.grid(row=0, column=3, padx=(6, 0))
        ttk.Label(pane, text="搜索字体").grid(row=1, column=0, sticky="w", pady=12)
        ttk.Entry(pane, textvariable=self.search).grid(row=1, column=1, sticky="ew")
        ttk.Label(pane, textvariable=self.count).grid(row=1, column=2, columnspan=2, sticky="e")

        table = ttk.Frame(pane)
        table.grid(row=2, column=0, columnspan=4, sticky="nsew")
        table.rowconfigure(0, weight=1)
        table.columnconfigure(0, weight=1)
        self.tree = ttk.Treeview(table, columns=("font", "path"), show="headings", selectmode="extended")
        self.tree.heading("font", text="字体名称")
        self.tree.heading("path", text="缓存内的源文件")
        self.tree.column("font", width=round(215 * scale), minwidth=110)
        self.tree.column("path", width=round(410 * scale), minwidth=145)
        self.tree.grid(row=0, column=0, sticky="nsew")
        bar = ttk.Scrollbar(table, orient="vertical", command=self.tree.yview)
        bar.grid(row=0, column=1, sticky="ns")
        self.tree.configure(yscrollcommand=bar.set)
        self.tree.bind("<<TreeviewSelect>>", lambda _: self.update_controls())
        self.tree.bind("<Control-a>", self.select_all)
        if sys.platform == "darwin":
            self.tree.bind("<Command-a>", self.select_all)

        actions = ttk.Frame(pane)
        actions.grid(row=3, column=0, columnspan=4, sticky="ew", pady=(12, 6))
        self.selected_button = ttk.Button(actions, text="导出选中…", command=lambda: self.export(False))
        self.all_button = ttk.Button(actions, text="导出全部结果…", command=lambda: self.export(True))
        self.stop_button = ttk.Button(actions, text="取消任务", command=self.stop)
        self.open_button = ttk.Button(actions, text="打开导出目录", command=self.open_destination)
        for button in (self.selected_button, self.all_button, self.stop_button):
            button.pack(side="left", padx=(0, 6))
        self.open_button.pack(side="right")
        self.progress = ttk.Progressbar(pane, mode="indeterminate")
        self.progress.grid(row=4, column=0, columnspan=4, sticky="ew", pady=4)
        ttk.Label(pane, textvariable=self.status).grid(row=5, column=0, columnspan=3, sticky="w")
        self.details = ttk.Button(pane, text="查看问题", command=self.show_errors)
        self.details.grid(row=5, column=3, sticky="e")
        self.search.trace_add("write", self.queue_filter)
        self.update_controls()
        root.protocol("WM_DELETE_WINDOW", self.close)
        if sys.platform == "darwin":
            root.createcommand("::tk::mac::Quit", self.close)
        root.after(40, self.poll)
        if self.source:
            root.after_idle(self.start_scan)

    def update_controls(self):
        idle = self.job is None
        ready = idle and self.filter_after is None and self.rendered == len(self.rows)
        selected = len(self.tree.selection())
        self.count.set(f"显示 {len(self.visible)} / {len(self.rows)} 个文件")
        states = ((self.choose, idle), (self.rescan, idle and self.source),
                  (self.selected_button, ready and selected), (self.all_button, ready and self.visible),
                  (self.stop_button, not idle and not self.cancel.is_set()),
                  (self.open_button, self.destination), (self.details, self.error_count))
        for button, enabled in states:
            button.state(["!disabled" if enabled else "disabled"])

    def choose_source(self):
        name = filedialog.askdirectory(parent=self.root, title="选择字体缓存文件夹",
                                       initialdir=str(self.source or Path.home()), mustexist=True)
        if name:
            self.automatic_source = False
            self.source = Path(name)
            self.source_text.set(name)
            self.start_scan()

    def select_all(self, _):
        self.tree.selection_set(self.tree.get_children())
        return "break"

    def queue_filter(self, *_):
        if self.filter_after is not None:
            self.root.after_cancel(self.filter_after)
        self.filter_after = self.root.after(120, self.filter_timer)
        self.update_controls()

    def filter_timer(self):
        self.filter_after = None
        self.reset_filter()

    def reset_filter(self):
        if self.filter_after is not None:
            self.root.after_cancel(self.filter_after)
            self.filter_after = None
        self.term = self.search.get().strip().casefold()
        children = self.tree.get_children()
        if children:
            self.tree.delete(*children)
        self.visible.clear()
        self.rendered = 0
        self.queue_render()

    def queue_render(self):
        if self.render_after is None:
            self.render_after = self.root.after(1, self.draw_rows)

    def draw_rows(self):
        self.render_after = None
        end = min(len(self.rows), self.rendered + 100)
        for i in range(self.rendered, end):
            path, label, text = self.rows[i]
            if self.term in text:
                self.tree.insert("", "end", iid=str(i), values=(label, str(path.relative_to(self.source))))
                self.visible.append(i)
        self.rendered = end
        self.update_controls()
        if end < len(self.rows):
            self.queue_render()

    def begin(self, name, worker, *args):
        if self.job:
            return
        self.job = name
        self.cancel = threading.Event()
        self.errors.clear()
        self.error_count = 0
        self.last_counts = (0, 0, 0, 0)
        self.update_controls()
        threading.Thread(target=worker, args=(*args, self.cancel, self.events), daemon=True).start()

    def start_scan(self):
        if not self.source or self.job:
            return
        self.rows.clear()
        self.reset_filter()
        self.status.set("正在扫描文件夹，找到的字体会陆续显示。")
        self.progress.configure(mode="indeterminate")
        self.progress.start(75)
        self.begin("扫描", scan_worker, self.source)

    def export(self, all_results):
        ids = self.visible if all_results else [int(v) for v in self.tree.selection()]
        paths = [self.rows[i][0] for i in ids]
        if not paths or self.job:
            return
        name = filedialog.askdirectory(parent=self.root, title="选择存放导出 TTF 的文件夹",
                                       initialdir=str(self.destination or Path.home()), mustexist=True)
        if not name:
            return
        dest = Path(name)
        if dest.resolve().is_relative_to(self.source.resolve()):
            messagebox.showwarning("请选择其他文件夹", "请把导出的字体放在来源文件夹以外。", parent=self.root)
            return
        self.destination = dest
        self.progress.configure(mode="determinate", maximum=len(paths), value=0)
        self.status.set(f"正在校验并导出 {len(paths)} 个文件…")
        self.begin("导出", export_worker, paths, dest)

    def stop(self):
        self.cancel.set()
        self.status.set("正在取消，当前文件处理完成后停止。")
        self.update_controls()

    def open_destination(self):
        try:
            if sys.platform == "darwin":
                subprocess.Popen(["/usr/bin/open", str(self.destination)])
            else:
                os.startfile(self.destination)
        except OSError as exc:
            messagebox.showerror("打开文件夹失败", str(exc), parent=self.root)

    def show_errors(self):
        win = tk.Toplevel(self.root)
        win.title(f"问题详情（共 {self.error_count} 条）")
        box = tk.Text(win, width=76, height=18, wrap="word")
        box.pack(fill="both", expand=True)
        box.insert("end", "\n\n".join(self.errors))
        if self.error_count > len(self.errors):
            box.insert("end", f"\n\n仅显示前 {len(self.errors)} 条。")
        box.configure(state="disabled")

    def poll(self):
        until = time.monotonic() + 0.014
        while time.monotonic() < until:
            try:
                kind, value = self.events.get_nowait()
            except Empty:
                break
            if kind == "rows":
                for path, names in value:
                    self.rows.append((path, names[0], (" ".join(names)+" "+str(path)).casefold()))
                self.queue_render()
            elif kind == "error":
                self.error_count += 1
                if len(self.errors) < 100:
                    self.errors.append(value)
            elif kind == "progress":
                self.last_counts = value
                self.progress["value"] = value[0]
                self.status.set(f"已处理 {value[0]} / {int(self.progress['maximum'])} 个文件")
            elif kind == "finished":
                job, cancelled = value
                self.job = None
                self.progress.stop()
                verb = "已取消" if cancelled else "结束"
                if job == "扫描":
                    self.progress["value"] = 0
                    at_default = self.automatic_source and self.source == self.known_cache
                    if (at_default and not self.rows and not cancelled and not self.cancel.is_set()
                            and not self.closing and not self.error_count):
                        self.source = self.known_cache.parent.parent
                        self.source_text.set(str(self.source))
                        self.start_scan()
                        self.status.set("旧缓存目录没有可识别的字体，正在字由应用目录内继续查找。")
                        continue
                    tip = ""
                    if not self.rows:
                        tip = "可选择其他来源文件夹再试。"
                    elif at_default and not cancelled:
                        tip = "如有遗漏，可选择字由的上层目录再查。"
                    self.status.set(f"扫描{verb}，找到 {len(self.rows)} 个候选文件。{tip}")
                else:
                    _, new, same, _ = self.last_counts
                    self.status.set(f"导出{verb}。新增 {new}，相同内容 {same}，失败 {self.error_count}。")
                self.update_controls()
        if self.closing and self.job is None:
            self.root.destroy()
            return
        self.root.after(40, self.poll)

    def close(self):
        if self.job is None:
            self.root.destroy()
        else:
            self.cancel.set()
            self.closing = True
            self.root.withdraw()


def main():
    if os.name == "nt":
        import ctypes
        ctypes.windll.user32.SetProcessDPIAware()
    root = tk.Tk()
    FontExporter(root)
    root.mainloop()


if __name__ == "__main__":
    main()
