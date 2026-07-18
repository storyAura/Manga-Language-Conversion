"""MLC 主窗口：文件列表 + 双栏预览 + 试译/批量翻译。

线程模型：翻译在后台线程跑（不卡界面），结果通过 queue 传回，
主线程用 after() 轮询队列更新界面 —— Tkinter 的控件只能在主线程碰。
界面文案全部经 i18n.t() 取词，切换界面语言时整体重建控件。
"""
from __future__ import annotations

import os
import queue
import sys
import threading
import time
import traceback
from collections import OrderedDict
from dataclasses import dataclass, replace
from pathlib import Path

import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from PIL import Image

from .. import __version__, fsutil, pageio
from ..config import default_export_dir, load_config, save_config
from ..i18n import UI_LANGS, get_language, set_language, t
from ..langs import LANGS
from ..log import get_logger
from .dialogs import LLMDialog
from .widgets import ImageCanvas

log = get_logger(__name__)

# 预览缓存的内存预算：超出后淘汰最久未看的条目。
# 原图缓存另有条数上限；译图淘汰时只丢位图，识别/翻译结果（轻量）保留。
_ORIG_CACHE_MAX_ITEMS = 6
_ORIG_CACHE_BUDGET = 256 * 1024 * 1024
_RESULT_CACHE_BUDGET = 256 * 1024 * 1024


def _image_bytes(img: Image.Image | None) -> int:
    if img is None:
        return 0
    return img.width * img.height * len(img.getbands())

_IMAGE_FILETYPES = [
    ("Images", "*.png *.jpg *.jpeg *.webp *.bmp"),
    ("All files", "*.*"),
]


def translator_labels() -> dict[str, str]:
    # echo 是开发/测试用翻译器（原样返回），只在 CLI 提供，不进 GUI 选项。
    # 配置里若残留 echo（或未知值），_CodeCombo 会自动落到第一项"免费"。
    return {
        "free": t("tr_free"),
        "bing": t("tr_bing"),
        "google": t("tr_google"),
        "mymemory": t("tr_mymemory"),
        "llm": t("tr_llm"),
    }


def ocr_labels() -> dict[str, str]:
    return {
        "auto": t("ocr_auto"),
        "mangaocr": t("ocr_mangaocr"),
        "paddle": t("ocr_paddle"),
        "paddle-server": t("ocr_paddle_server"),
        "tesseract": t("ocr_tesseract"),
    }


def direction_labels() -> dict[str, str]:
    return {"auto": t("dir_auto"), "horizontal": t("dir_horizontal"), "vertical": t("dir_vertical")}


def inpaint_labels() -> dict[str, str]:
    return {"auto": t("inp_auto"), "fill": t("inp_fill"), "inpaint": t("inp_inpaint")}


def format_labels() -> dict[str, str]:
    return {"keep": t("fmt_keep"), "png": t("fmt_png"), "jpg": t("fmt_jpg")}


# 译文字号整体缩放的档位（code 是缩放系数字符串，label 直接显示百分比）
FONT_SCALE_CHOICES = ("0.7", "0.8", "0.9", "1.0", "1.1", "1.2", "1.35", "1.5")


def font_scale_labels() -> dict[str, str]:
    return {c: f"{round(float(c) * 100)}%" for c in FONT_SCALE_CHOICES}


@dataclass(frozen=True)
class PageItem:
    """列表中的一项：一张图片，或 PDF 的某一页。"""

    path: Path
    page_index: int = -1  # -1 = 普通图片；>=0 = PDF 页码

    @property
    def label(self) -> str:
        if self.page_index >= 0:
            return f"{self.path.name} · P{self.page_index + 1}"
        return self.path.name


class _CodeCombo(ttk.Combobox):
    """显示本地化标签、取值返回内部代码的下拉框。"""

    def __init__(self, master, labels: dict[str, str], current: str, width=16):
        self._by_label = {v: k for k, v in labels.items()}
        super().__init__(
            master, values=list(labels.values()), state="readonly", width=width
        )
        self.set(labels.get(current) or next(iter(labels.values())))

    @property
    def code(self) -> str:
        return self._by_label[self.get()]


class MlcApp(tk.Tk):
    def __init__(self) -> None:
        _enable_dpi_awareness()
        super().__init__()
        self.title(f"Manga Language Conversion (MLC) v{__version__}")
        self.geometry("1280x800")
        self.minsize(1000, 640)

        self.cfg = load_config()
        set_language(self.cfg.ui_lang)
        self.items: list[PageItem] = []
        # item -> (译图|None, PageResult, 配置签名)；LRU + 字节预算，
        # 超预算丢位图留结果，签名不匹配的旧译图不再展示
        self.results: OrderedDict[PageItem, tuple] = OrderedDict()
        self._orig_cache: OrderedDict[PageItem, Image.Image] = OrderedDict()
        self._cache_lock = threading.Lock()  # 缓存会被主线程和工作线程同时访问
        self._engine_cache: dict = {}
        self._engine_lock = threading.Lock()  # 预热线程与主线程共享引擎缓存
        self._translator_cache: dict = {}
        self.queue: queue.Queue = queue.Queue()
        self.worker: threading.Thread | None = None
        self.cancel_event = threading.Event()
        # 预览加载：常驻单工作线程 + "最新待载页"，快速翻页只加载最后停留的
        # 那一页，不会积累几十个各自渲染整页 PDF 的线程
        self._load_cond = threading.Condition()
        self._load_pending: PageItem | None = None
        self._load_current: PageItem | None = None
        self._load_thread: threading.Thread | None = None
        self._shown_item: PageItem | None = None
        # 当前页的独立记录：Tk 控件间的选择竞争、界面重建都可能清掉
        # Listbox 的临时选择状态，它不能是"当前页"的唯一数据源
        self._current_index: int | None = None
        self._show_boxes_value = True  # 跨界面重建保留"显示检测框"勾选
        self._warming = False  # 引擎预热线程进行中

        self._build_ui()
        self.after(80, self._poll_queue)
        self.after(800, self._check_startup_engine)  # 首次启动就把缺的引擎装好
        self.after(1500, self._warm_engine_async)    # 空闲期预加载模型，点击时不再卡
        self.protocol("WM_DELETE_WINDOW", self._on_close)

    # ------------------------------------------------------------ UI 构建

    def _build_ui(self) -> None:
        lang_labels = {code: f"{code} · {name}" for code, name in LANGS.items()}

        # 顶部拆成三行：文件操作 / 语言与翻译器 / OCR 与排版选项。
        # 单行塞下全部控件在英文界面 + 窄窗口（约 1000px）下会被裁切。
        top = ttk.Frame(self, padding=(10, 8, 10, 2))
        top.pack(fill="x")
        ttk.Button(top, text=t("add_images"), command=self._add_images).pack(side="left")
        ttk.Button(top, text=t("add_folder"), command=self._add_folder).pack(side="left", padx=(6, 0))
        ttk.Button(top, text=t("add_pdf"), command=self._add_pdf).pack(side="left", padx=(6, 0))
        ttk.Button(top, text=t("clear"), command=self._clear_items).pack(side="left", padx=(6, 18))
        # 界面语言切换与检测框开关（第一行靠右，不与翻译设置抢宽度）
        self.uilang_combo = _CodeCombo(top, dict(UI_LANGS), get_language(), width=9)
        self.uilang_combo.pack(side="right")
        self.uilang_combo.bind("<<ComboboxSelected>>", lambda _e: self._on_ui_lang_change())
        ttk.Label(top, text=t("ui_language")).pack(side="right", padx=(0, 4))
        self.show_boxes = tk.BooleanVar(value=self._show_boxes_value)
        ttk.Checkbutton(
            top, text=t("show_boxes"), variable=self.show_boxes,
            command=self._on_show_boxes_toggle,
        ).pack(side="right", padx=(0, 14))

        langs_row = ttk.Frame(self, padding=(10, 2, 10, 2))
        langs_row.pack(fill="x")
        ttk.Label(langs_row, text=t("source_lang")).pack(side="left")
        self.source_combo = _CodeCombo(langs_row, lang_labels, self.cfg.source_lang, width=13)
        self.source_combo.pack(side="left", padx=(4, 10))
        self.source_combo.bind(
            "<<ComboboxSelected>>", lambda _e: self._on_setting_change(warm=True)
        )
        ttk.Label(langs_row, text=t("target_lang")).pack(side="left")
        self.target_combo = _CodeCombo(langs_row, lang_labels, self.cfg.target_lang, width=13)
        self.target_combo.pack(side="left", padx=(4, 10))
        self.target_combo.bind(
            "<<ComboboxSelected>>", lambda _e: self._on_setting_change()
        )
        ttk.Label(langs_row, text=t("translator")).pack(side="left")
        self.translator_combo = _CodeCombo(langs_row, translator_labels(), self.cfg.translator, width=15)
        self.translator_combo.pack(side="left", padx=(4, 6))
        self.translator_combo.bind(
            "<<ComboboxSelected>>", lambda _e: self._on_setting_change()
        )
        ttk.Button(langs_row, text=t("llm_settings"), command=self._open_llm_dialog).pack(
            side="left", padx=(0, 10)
        )

        opts = ttk.Frame(self, padding=(10, 0, 10, 6))
        opts.pack(fill="x")
        ttk.Label(opts, text="OCR").pack(side="left")
        self.ocr_combo = _CodeCombo(opts, ocr_labels(), self.cfg.ocr, width=20)
        self.ocr_combo.pack(side="left", padx=(4, 10))
        self.ocr_combo.bind(
            "<<ComboboxSelected>>", lambda _e: self._on_setting_change(warm=True)
        )
        ttk.Label(opts, text=t("direction")).pack(side="left")
        self.direction_combo = _CodeCombo(opts, direction_labels(), self.cfg.text_direction, width=8)
        self.direction_combo.pack(side="left", padx=(4, 10))
        self.direction_combo.bind(
            "<<ComboboxSelected>>", lambda _e: self._on_setting_change()
        )
        ttk.Label(opts, text=t("inpaint")).pack(side="left")
        self.inpaint_combo = _CodeCombo(opts, inpaint_labels(), self.cfg.inpaint, width=9)
        self.inpaint_combo.pack(side="left", padx=(4, 10))
        self.inpaint_combo.bind(
            "<<ComboboxSelected>>", lambda _e: self._on_setting_change()
        )
        ttk.Label(opts, text=t("out_format")).pack(side="left")
        self.format_combo = _CodeCombo(opts, format_labels(), self.cfg.out_format, width=10)
        self.format_combo.pack(side="left", padx=(4, 10))
        ttk.Label(opts, text=t("font_scale_label")).pack(side="left")
        self.fontscale_combo = _CodeCombo(
            opts, font_scale_labels(), self._font_scale_code(self.cfg.font_scale), width=6
        )
        self.fontscale_combo.pack(side="left", padx=(4, 10))
        self.fontscale_combo.bind(
            "<<ComboboxSelected>>", lambda _e: self._on_setting_change()
        )

        main = ttk.PanedWindow(self, orient="horizontal")
        main.pack(fill="both", expand=True, padx=10, pady=4)

        left = ttk.Frame(main)
        main.add(left, weight=0)
        ttk.Label(left, text=t("page_list")).pack(anchor="w")
        list_wrap = ttk.Frame(left)
        list_wrap.pack(fill="both", expand=True)
        # exportselection=False：Listbox 默认与其他控件（如 Combobox 的
        # 下拉列表）竞争"选择所有权"，用户一改下拉选项页面选择就被清空
        self.listbox = tk.Listbox(
            list_wrap, width=34, activestyle="dotbox", exportselection=False
        )
        scroll = ttk.Scrollbar(list_wrap, command=self.listbox.yview)
        self.listbox.configure(yscrollcommand=scroll.set)
        self.listbox.pack(side="left", fill="both", expand=True)
        scroll.pack(side="left", fill="y")
        self.listbox.bind("<<ListboxSelect>>", lambda _e: self._on_page_select())
        # 删除单页：Delete 键或右键菜单
        self.listbox.bind("<Delete>", lambda _e: self._remove_selected())
        self.listbox.bind("<Button-3>", self._on_page_context_menu)
        self._page_menu = tk.Menu(self.listbox, tearoff=0)
        self._page_menu.add_command(label=t("remove_page"), command=self._remove_selected)

        right = ttk.Frame(main)
        main.add(right, weight=1)
        right.columnconfigure(0, weight=1)
        right.columnconfigure(1, weight=1)
        right.rowconfigure(1, weight=1)
        ttk.Label(right, text=t("original")).grid(row=0, column=0)
        ttk.Label(right, text=t("translated")).grid(row=0, column=1)
        self.canvas_src = ImageCanvas(right, placeholder=t("placeholder_src"))
        self.canvas_src.grid(row=1, column=0, sticky="nsew", padx=(0, 3))
        self.canvas_dst = ImageCanvas(right, placeholder=t("placeholder_dst"))
        self.canvas_dst.grid(row=1, column=1, sticky="nsew", padx=(3, 0))
        self.canvas_src.link(self.canvas_dst)   # 双栏联动：一边缩放拖动，另一边跟随
        self.canvas_dst.link(self.canvas_src)
        ttk.Label(
            right, text=t("canvas_hint"),
            foreground="#888", font=("Microsoft YaHei UI", 9),
        ).grid(row=2, column=0, columnspan=2, pady=(2, 0))

        bottom = ttk.Frame(self, padding=(10, 4, 10, 8))
        bottom.pack(fill="x")
        self.test_btn = ttk.Button(bottom, text=t("test_page"), command=self._start_test)
        self.test_btn.pack(side="left")
        self.batch_btn = ttk.Button(bottom, text=t("batch_export"), command=self._start_batch)
        self.batch_btn.pack(side="left", padx=(6, 0))
        self.stop_btn = ttk.Button(bottom, text=t("stop"), command=self._stop, state="disabled")
        self.stop_btn.pack(side="left", padx=(6, 0))
        ttk.Button(bottom, text=t("open_export"), command=self._open_export_folder).pack(
            side="left", padx=(6, 12)
        )
        self.progress = ttk.Progressbar(bottom, length=180, mode="determinate")
        self.progress.pack(side="left", padx=(0, 12))
        self.status_var = tk.StringVar(value=t("status_ready"))
        ttk.Label(bottom, textvariable=self.status_var, anchor="w").pack(
            side="left", fill="x", expand=True
        )

    # ------------------------------------------------------------ 界面语言

    def _on_ui_lang_change(self) -> None:
        code = self.uilang_combo.code
        if code == get_language():
            return
        if self.worker and self.worker.is_alive():
            self.uilang_combo.set(UI_LANGS[get_language()])  # 还原选择
            messagebox.showinfo(t("ui_language"), t("switch_lang_busy"), parent=self)
            return
        set_language(code)
        self.cfg = replace(self._collect_config(), ui_lang=code)
        save_config(self.cfg)
        self._rebuild_ui()

    def _rebuild_ui(self) -> None:
        """切换界面语言后重建所有控件；页面列表、翻译结果、当前页、
        检测框开关和预览缩放位置全部保留。"""
        index = self._current_index
        self._show_boxes_value = self.show_boxes.get()
        view = (self.canvas_src._scale, self.canvas_src._ox, self.canvas_src._oy)
        for widget in self.winfo_children():
            widget.destroy()
        self._build_ui()
        for item in self.items:
            self.listbox.insert("end", item.label)
        self._shown_item = None
        if index is not None and self.items:
            index = min(index, len(self.items) - 1)
            self._current_index = index
            self.listbox.selection_set(index)
            self.listbox.see(index)
            self._refresh_preview()
            # 原图仍在缓存时立即恢复缩放位置（后台加载中的页面无位置可恢复）
            self.canvas_src._apply_view(*view)
            self.canvas_dst._apply_view(*view)

    # ------------------------------------------------------------ 设置变化

    def _on_setting_change(self, warm: bool = False) -> None:
        """任何影响翻译输出的设置变化：刷新预览（配置签名不匹配的旧译图
        会被立即撤下，避免误当当前设置的结果）；源语言/OCR 变化顺带预热。"""
        if warm:
            self._warm_engine_async()
        self._refresh_preview()

    def _on_show_boxes_toggle(self) -> None:
        self._show_boxes_value = self.show_boxes.get()
        self._refresh_preview()

    @staticmethod
    def _font_scale_code(value: float) -> str:
        """把配置里的缩放值对到最接近的下拉档位。"""
        return min(FONT_SCALE_CHOICES, key=lambda c: abs(float(c) - value))

    def _config_signature(self) -> tuple:
        """影响翻译输出的全部设置——译图缓存按它判定是否还算"当前结果"。"""
        return (
            self.source_combo.code,
            self.target_combo.code,
            self.translator_combo.code,
            self.ocr_combo.code,
            self.direction_combo.code,
            self.inpaint_combo.code,
            self.fontscale_combo.code,
            self.cfg.llm,
        )

    # ------------------------------------------------------------ 文件管理

    def _add_images(self) -> None:
        names = filedialog.askopenfilenames(title=t("add_images"), filetypes=_IMAGE_FILETYPES)
        self._append_items([PageItem(Path(n)) for n in names])

    def _add_folder(self) -> None:
        folder = filedialog.askdirectory(title=t("add_folder"))
        if not folder:
            return
        files = pageio.collect_inputs(Path(folder))
        items: list[PageItem] = []
        for f in files:
            if pageio.is_pdf(f):
                items.extend(self._expand_pdf(f))
            else:
                items.append(PageItem(f))
        if not items:
            messagebox.showwarning(t("add_folder"), t("folder_empty"), parent=self)
        self._append_items(items)

    def _add_pdf(self) -> None:
        name = filedialog.askopenfilename(title=t("add_pdf"), filetypes=[("PDF", "*.pdf")])
        if name:
            self._append_items(self._expand_pdf(Path(name)))

    def _expand_pdf(self, path: Path) -> list[PageItem]:
        try:
            count = pageio.pdf_page_count(path)
        except Exception as e:
            messagebox.showerror(t("pdf_open_failed"), f"{path.name}: {e}", parent=self)
            return []
        return [PageItem(path, i) for i in range(count)]

    def _append_items(self, items: list[PageItem]) -> None:
        existing = set(self.items)
        added = [it for it in items if it not in existing]
        self.items.extend(added)
        for it in added:
            self.listbox.insert("end", it.label)
        if added and not self.listbox.curselection():
            self.listbox.selection_set(0)
            self._current_index = 0
            self._refresh_preview()
        if added:
            self._set_status(t("status_added", n=len(added), total=len(self.items)))

    def _clear_items(self) -> None:
        self.items.clear()
        self.results.clear()
        self._shown_item = None
        self._current_index = None
        with self._cache_lock:
            self._orig_cache.clear()
        with self._load_cond:
            self._load_pending = None  # 丢弃还没开始的预览加载请求
        self.listbox.delete(0, "end")
        self.canvas_src.set_image(None)
        self.canvas_dst.set_image(None)
        self._set_status(t("status_cleared"))

    def _on_page_select(self) -> None:
        selection = self.listbox.curselection()
        if selection:
            self._current_index = selection[0]
        self._refresh_preview()

    def _on_page_context_menu(self, event) -> None:
        """右键：先选中点击处的页，再弹出操作菜单。"""
        index = self.listbox.nearest(event.y)
        if not (0 <= index < len(self.items)):
            return
        self.listbox.selection_clear(0, "end")
        self.listbox.selection_set(index)
        self._on_page_select()
        try:
            self._page_menu.tk_popup(event.x_root, event.y_root)
        finally:
            self._page_menu.grab_release()

    def _remove_selected(self) -> None:
        """把当前页从列表移除（不删除磁盘文件），并清掉它的缓存。"""
        item = self._selected_item()
        if item is None:
            return
        index = self.items.index(item)
        self.items.pop(index)
        self.listbox.delete(index)
        self.results.pop(item, None)
        with self._cache_lock:
            self._orig_cache.pop(item, None)
        with self._load_cond:
            if self._load_pending == item:
                self._load_pending = None
        if not self.items:
            self._current_index = None
            self._shown_item = None
            self.canvas_src.set_image(None)
            self.canvas_dst.set_image(None)
            return
        new_index = min(index, len(self.items) - 1)
        self._current_index = new_index
        self.listbox.selection_clear(0, "end")
        self.listbox.selection_set(new_index)
        self._shown_item = None  # 换页了，强制重置预览视图
        self._refresh_preview()

    def _selected_item(self) -> PageItem | None:
        selection = self.listbox.curselection()
        if selection:
            return self.items[selection[0]]
        # Listbox 的临时选择可能被控件间竞争等外因清掉：
        # 回退到独立保存的"当前页"，并顺手恢复列表高亮
        if self._current_index is not None and self._current_index < len(self.items):
            self.listbox.selection_set(self._current_index)
            return self.items[self._current_index]
        return None

    def _load_original(self, item: PageItem) -> Image.Image:
        with self._cache_lock:
            if item in self._orig_cache:
                self._orig_cache.move_to_end(item)
                return self._orig_cache[item]
        # 读盘/渲染放在锁外（可能耗时数秒），两个线程偶尔重复加载同一页无害
        if item.page_index >= 0:
            img = pageio.load_pdf_page(item.path, item.page_index, self.cfg.pdf_dpi)
        else:
            img = pageio.load_image(item.path)
        with self._cache_lock:
            self._orig_cache[item] = img
            self._orig_cache.move_to_end(item)
            # 条数与字节双预算：六张超长条漫画也可能吃掉几个 GB，
            # 字节预算兜底（至少保留当前这一张）
            total = sum(_image_bytes(im) for im in self._orig_cache.values())
            while len(self._orig_cache) > 1 and (
                len(self._orig_cache) > _ORIG_CACHE_MAX_ITEMS
                or total > _ORIG_CACHE_BUDGET
            ):
                _, dropped = self._orig_cache.popitem(last=False)
                total -= _image_bytes(dropped)
        return img

    # ------------------------------------------------------------ 预览

    def _refresh_preview(self) -> None:
        item = self._selected_item()
        if item is None:
            return
        with self._cache_lock:
            orig = self._orig_cache.get(item)
            if orig is not None:
                self._orig_cache.move_to_end(item)
        if orig is None:
            # 大图/PDF 页读盘要花时间，放后台线程，不冻住界面
            self.canvas_src.show_message(t("loading_page"))
            self.canvas_dst.set_image(None)
            self._load_in_background(item)
            return
        reset = item != self._shown_item  # 同一页刷新（如翻译完成）保持缩放位置
        self._shown_item = item
        entry = self.results.get(item)
        if entry:
            self.results.move_to_end(item)  # 正在看的结果最后淘汰
        # 结果带着生成时的配置签名：语言/翻译器/OCR 等设置改了以后，
        # 旧译图立即撤下不再展示（缓存保留，把设置改回去即恢复），
        # 避免"目标语言已是英语、右边却还挂着中文译图"的错觉
        stale = entry is not None and entry[2] != self._config_signature()
        # 检测框以画布矢量叠加绘制，不再复制整张原图（大图省一份整页内存）
        boxes = None
        if entry and not stale and self.show_boxes.get():
            boxes = [r.box for r in entry[1].regions]
        self.canvas_src.set_image(orig, reset_view=reset, overlay_boxes=boxes)
        self.canvas_dst.set_image(
            entry[0] if entry and not stale else None, reset_view=reset
        )

    def _load_in_background(self, item: PageItem) -> None:
        """请求后台加载某页原图。

        单工作线程 + 只保留"最新待载页"：快速按方向键翻过几十页时，
        中间页的请求被后来的覆盖，不会积累一堆无人再看的整页渲染。
        """
        with self._load_cond:
            if item in (self._load_current, self._load_pending):
                return
            self._load_pending = item
            if self._load_thread is None or not self._load_thread.is_alive():
                self._load_thread = threading.Thread(
                    target=self._load_loop, daemon=True
                )
                self._load_thread.start()
            self._load_cond.notify()

    def _load_loop(self) -> None:
        while True:
            with self._load_cond:
                while self._load_pending is None:
                    self._load_cond.wait()
                item = self._load_pending
                self._load_pending = None
                self._load_current = item
            try:
                self._load_original(item)
                self.queue.put(("orig", item, ""))
            except Exception as e:
                self.queue.put(("orig-failed", item, str(e)))
            finally:
                with self._load_cond:
                    self._load_current = None

    # ------------------------------------------------------------ 配置

    def _collect_config(self):
        return replace(
            self.cfg,
            ui_lang=get_language(),
            source_lang=self.source_combo.code,
            target_lang=self.target_combo.code,
            translator=self.translator_combo.code,
            ocr=self.ocr_combo.code,
            text_direction=self.direction_combo.code,
            inpaint=self.inpaint_combo.code,
            out_format=self.format_combo.code,
            font_scale=float(self.fontscale_combo.code),
        )

    def _get_engine(self, choice: str, lang: str):
        """线程安全地取（或创建）OCR 引擎实例。

        缓存 key 用解析后的实际引擎名：auto/ja 和 mangaocr/ja 指向同一个
        实例，同一个模型不会被加载两份。加锁保证预热线程与主线程并发
        首次访问时只创建一个实例（模型加载本身另有引擎内部的锁保护）。
        """
        from ..ocr import resolve_engine, resolve_engine_name

        key = (resolve_engine_name(choice, lang), lang)
        with self._engine_lock:
            engine = self._engine_cache.get(key)
            if engine is None:
                engine = resolve_engine(choice, lang)
                self._engine_cache[key] = engine
        return engine

    def _make_pipeline(self):
        from ..core.pipeline import Pipeline, PipelineOptions
        from ..translate import create_translator

        self.cfg = self._collect_config()
        save_config(self.cfg)
        options = PipelineOptions.from_config(self.cfg)

        engine = self._get_engine(options.ocr, options.source_lang)
        tr_key = (options.translator, options.llm)
        if tr_key not in self._translator_cache:
            self._translator_cache[tr_key] = create_translator(options.translator, options.llm)

        def progress(stage: str, current: int, total: int, message: str) -> None:
            self.queue.put(("status", message))
            if stage in ("file", "page") and total > 0:
                self.queue.put(("progress", current, total))

        return Pipeline(
            options,
            translator=self._translator_cache[tr_key],
            ocr_engine=engine,
            progress=progress,
            cancel_check=self.cancel_event.is_set,
        )

    def _make_pipeline_safe(self, retry=None):
        """在主线程构建流水线（要读界面控件）。

        缺 OCR 引擎时弹出"自动安装"流程，装好后通过 retry 重新发起原操作。
        """
        from ..ocr import OcrEngineMissing

        try:
            return self._make_pipeline()
        except OcrEngineMissing as e:
            self._offer_install(e, retry)
            return None
        except Exception as e:
            messagebox.showerror(t("cannot_start"), str(e), parent=self)
            return None

    def _offer_install(self, exc, retry=None) -> None:
        """询问并自动安装缺失的 OCR 引擎。"""
        from ..installer import ENGINE_SIZE_HINT

        if not exc.candidates:
            messagebox.showerror(t("cannot_start"), str(exc), parent=self)
            return
        engine = exc.candidates[0]
        label = ocr_labels().get(engine, engine)
        lang_name = LANGS.get(exc.lang, exc.lang)
        size = ENGINE_SIZE_HINT.get(engine, "")
        if not messagebox.askyesno(
            t("install_missing_title"),
            t("install_prompt", lang=lang_name, engine=label, size=size),
            parent=self,
        ):
            self._set_status(t("install_cancelled", engine=engine))
            return

        from .dialogs import InstallDialog

        def on_done(success: bool, error: str) -> None:
            if success:
                with self._engine_lock:
                    self._engine_cache.clear()
                self._set_status(t("install_done", engine=label))
                if retry:
                    retry()
            else:
                messagebox.showerror(t("install_failed_title"), error, parent=self)
                self._set_status(t("status_install_failed"))

        InstallDialog(self, engine, on_done)

    def _warm_engine_async(self) -> None:
        """后台预加载当前源语言的 OCR 引擎和模型。

        模型加载（PyTorch / Paddle 的 C++ 初始化）会长时间占着 GIL，
        即使在工作线程也会拖卡界面。把它挪到启动后的空闲期完成，
        用户点「试译」时模型已经就绪，不再有加载卡顿。
        """
        if self._warming or (self.worker and self.worker.is_alive()):
            return
        from ..ocr import ENGINE_PRIORITY, engine_available

        lang = self.source_combo.code
        choice = self.ocr_combo.code
        if choice == "auto":
            if not any(engine_available(c) for c in ENGINE_PRIORITY.get(lang, ())):
                return  # 缺引擎交给一键安装流程处理，这里不打扰
        elif not engine_available(choice):
            return
        self._warming = True
        self.queue.put(("status", t("warming")))

        def work() -> None:
            try:
                # 与正式任务共用 _get_engine：同一实例、同一把引擎内部锁，
                # 预热进行中用户点「试译」只会等待复用，不会双载模型
                engine = self._get_engine(choice, lang)
                tiny = Image.new("RGB", (48, 48), "white")
                if engine.detects:
                    engine.ocr_page(tiny, lang)  # 触发真实模型加载
                else:
                    engine.recognize(tiny, lang)
                self.queue.put(("status", t("warm_done")))
            except Exception:
                pass  # 预热失败不打扰；真正使用时会给出完整报错
            finally:
                self._warming = False

        threading.Thread(target=work, daemon=True).start()

    def _check_startup_engine(self) -> None:
        """启动时主动检查：当前源语言没有任何可用 OCR 引擎就提议安装。"""
        from ..ocr import AUTO_INSTALLABLE, ENGINE_PRIORITY, OcrEngineMissing, engine_available

        lang = self.source_combo.code
        priority = ENGINE_PRIORITY.get(lang, ())
        if any(engine_available(c) for c in priority):
            return
        candidates = [c for c in priority if c in AUTO_INSTALLABLE]
        exc = OcrEngineMissing(
            f"没有可用的 OCR 引擎（源语言 {lang}）", lang, candidates
        )
        self._offer_install(exc, retry=None)

    def _open_llm_dialog(self) -> None:
        dialog = LLMDialog(self, self.cfg.llm)
        self.wait_window(dialog)
        if dialog.result is not None:
            self.cfg = replace(self.cfg, llm=dialog.result)
            save_config(self.cfg)
            self._translator_cache.clear()
            self._set_status(t("llm_saved"))

    # ------------------------------------------------------------ 任务启动

    def _start_test(self) -> None:
        item = self._selected_item()
        if item is None:
            messagebox.showinfo(t("title_test"), t("msg_select_page"), parent=self)
            return
        pipeline = self._make_pipeline_safe(retry=self._start_test)
        if pipeline is None:
            return
        # 记下任务启动时的配置签名：结果回来后与之绑定，
        # 中途改设置不会让旧结果冒充新配置的结果
        self._start_worker(self._work_test, pipeline, item, self._config_signature())

    def _start_batch(self) -> None:
        if not self.items:
            messagebox.showinfo(t("title_batch"), t("msg_add_first"), parent=self)
            return
        pipeline = self._make_pipeline_safe(retry=self._start_batch)
        if pipeline is None:
            return
        # 默认导出到 软件目录/导出/日期/，无需选择
        out_dir = default_export_dir()
        out_dir.mkdir(parents=True, exist_ok=True)
        self._set_status(t("exporting_to", dir=out_dir))
        sources = list(dict.fromkeys(item.path for item in self.items))
        self._start_worker(self._work_batch, pipeline, sources, out_dir)

    def _open_export_folder(self) -> None:
        target = default_export_dir()
        if not target.exists():
            target = target.parent
            target.mkdir(parents=True, exist_ok=True)
        self._open_folder(target)

    @staticmethod
    def _open_folder(path: Path) -> None:
        try:
            if sys.platform == "win32":
                os.startfile(str(path))  # noqa: S606 - 打开资源管理器
        except OSError:
            pass

    def _start_worker(self, target, *args) -> None:
        if self.worker and self.worker.is_alive():
            return
        self.cancel_event.clear()
        self._set_running(True)
        self.worker = threading.Thread(target=target, args=args, daemon=True)
        self.worker.start()

    def _stop(self) -> None:
        self.cancel_event.set()
        self._set_status(t("status_stopping"))

    # ------------------------------------------------------------ 后台任务

    def _work_test(self, pipeline, item: PageItem, sig: tuple) -> None:
        from ..core.pipeline import MlcCancelled

        try:
            orig = self._load_original(item)
            out_img, result = pipeline.process_image(orig)
            self.queue.put(("preview", item, out_img, result, sig))
            dst = self._export_test_result(item, out_img, pipeline)
            self.queue.put(
                ("done", t("status_test_saved", n=len(result.regions), name=dst.name))
            )
        except MlcCancelled:
            self.queue.put(("done", t("status_stopped")))
        except Exception as e:
            log.debug("试译失败\n%s", traceback.format_exc())
            self.queue.put(("error", str(e)))

    @staticmethod
    def _export_test_result(item: PageItem, out_img, pipeline) -> Path:
        """试译完成后把译图自动写进导出目录（同名覆盖 = 重跑更新）。

        PDF 的单页导出为图片，文件名带页号；输出规划器保证绝不覆盖源文件。
        """
        out_dir = default_export_dir()
        if item.page_index >= 0:
            base = Path(f"{item.path.stem}_p{item.page_index + 1}.png")
        else:
            base = pageio.apply_format(Path(item.path.name), pipeline.opt.out_format)
        dst = fsutil.OutputPlanner([item.path]).claim(out_dir / base, pipeline.target)
        pageio.save_image(out_img, dst)
        return dst

    def _work_batch(self, pipeline, sources: list[Path], out_dir: Path) -> None:
        from ..core.pipeline import MlcCancelled

        try:
            outputs: list[Path] = []
            # 输出规划器：不同文件夹的同名文件互不覆盖，
            # 且任何输出都不会覆盖任何输入（比如翻译"导出"目录自己）
            planner = fsutil.OutputPlanner(sources)
            total = len(sources)
            for i, src in enumerate(sources):
                self.queue.put(("status", f"[{i + 1}/{total}] {src.name}"))
                self.queue.put(("progress", i, total))
                if pageio.is_pdf(src):
                    dst = out_dir / f"{src.stem}.{pipeline.target}.pdf"
                else:
                    dst = out_dir / pageio.apply_format(
                        Path(src.name), pipeline.opt.out_format
                    )
                dst = planner.claim(dst, pipeline.target)
                outputs.extend(pipeline.process_file(src, dst))
            self.queue.put(("progress", total, total))
            self.queue.put(
                ("done", t("status_batch_done", n=len(outputs), dir=out_dir), str(out_dir))
            )
        except MlcCancelled:
            self.queue.put(("done", t("status_stopped")))
        except Exception as e:
            log.debug("批量失败\n%s", traceback.format_exc())
            self.queue.put(("error", str(e)))

    # ------------------------------------------------------------ 主线程轮询

    def _poll_queue(self) -> None:
        try:
            while True:
                event = self.queue.get_nowait()
                kind = event[0]
                if kind == "status":
                    self._set_status(event[1])
                elif kind == "progress":
                    _, current, total = event
                    self.progress.configure(maximum=max(total, 1), value=current)
                elif kind == "preview":
                    _, item, out_img, result, sig = event
                    self._store_result(item, out_img, result, sig)
                    self._refresh_preview()
                elif kind == "orig":
                    if event[1] == self._selected_item():
                        self._refresh_preview()
                elif kind == "orig-failed":
                    self._set_status(t("load_failed", msg=event[2]))
                elif kind == "done":
                    self._set_running(False)
                    self._set_status(event[1])
                    if len(event) > 2 and event[2]:
                        self._open_folder(Path(event[2]))  # 批量完成后自动打开导出目录
                elif kind == "error":
                    self._set_running(False)
                    self._set_status(t("status_error", msg=event[1]))
                    messagebox.showerror(t("error_title"), event[1], parent=self)
        except queue.Empty:
            pass
        self.after(80, self._poll_queue)

    def _store_result(self, item: PageItem, out_img, result, sig: tuple) -> None:
        """记录试译结果（连同生成时的配置签名）并按字节预算淘汰：
        先丢最久没看的译图位图，识别/翻译结果（轻量）保留。"""
        self.results[item] = (out_img, result, sig)
        self.results.move_to_end(item)
        total = sum(_image_bytes(entry[0]) for entry in self.results.values())
        if total <= _RESULT_CACHE_BUDGET:
            return
        for key in list(self.results):
            if total <= _RESULT_CACHE_BUDGET:
                break
            if key == item:
                continue  # 刚出炉的这张必须保住
            img, res, old_sig = self.results[key]
            if img is not None:
                self.results[key] = (None, res, old_sig)
                total -= _image_bytes(img)

    def _set_running(self, running: bool) -> None:
        state = "disabled" if running else "normal"
        self.test_btn.configure(state=state)
        self.batch_btn.configure(state=state)
        self.stop_btn.configure(state="normal" if running else "disabled")
        if not running:
            self.progress.configure(value=0)

    def _set_status(self, text: str) -> None:
        self.status_var.set(text)

    def _on_close(self) -> None:
        try:
            self.cfg = self._collect_config()
            save_config(self.cfg)
        except Exception:
            pass
        if self.worker and self.worker.is_alive():
            # 直接销毁窗口会连带杀掉正在写文件的工作线程，可能产生损坏的输出。
            # 先请求取消，等它在安全检查点退出后再关窗。取消检查点密布在
            # 每个阶段和每次写盘之前，正常几秒内就会退出；60 秒的兜底
            # 只防极端卡死（写盘已全部原子化，即便兜底触发也不会损坏旧文件，
            # 至多残留一个无害的临时文件）。
            if not messagebox.askyesno(
                t("confirm_exit_title"), t("confirm_exit"), parent=self
            ):
                return
            self.cancel_event.set()
            self._set_status(t("status_safe_stop"))
            self._wait_worker_then_close(deadline=time.time() + 60)
            return
        self.cancel_event.set()
        self.destroy()

    def _wait_worker_then_close(self, deadline: float) -> None:
        if self.worker and self.worker.is_alive() and time.time() < deadline:
            self.after(150, lambda: self._wait_worker_then_close(deadline))
        else:
            self.destroy()


def _enable_dpi_awareness() -> None:
    """Windows 高分屏下让界面不发虚。"""
    if sys.platform == "win32":
        try:
            import ctypes

            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass


def run() -> None:
    app = MlcApp()
    app.mainloop()
