"""GUI 通用控件：支持缩放/平移/双栏同步的图片画布。

性能关键：永远只渲染"视口内可见的那一小块"（先裁剪再缩放），
所以无论页面多大（长条漫画几千万像素也一样），每次重绘的开销
都只和窗口大小成正比，滚轮缩放和拖动不会卡。
"""
from __future__ import annotations

import tkinter as tk

from PIL import Image, ImageTk

MAX_SCALE = 8.0  # 最大放大倍数（像素级查看）


def compute_viewport(
    iw: int, ih: int, cw: int, ch: int, scale: float, ox: float, oy: float
):
    """计算视口：给定图像/画布尺寸、缩放和偏移，返回渲染参数。

    返回 (crop, dest_size, dest_pos, (ox, oy))：
    crop=(x1,y1,x2,y2) 原图裁剪框；dest_size 渲染尺寸；dest_pos 画布摆放位置；
    末项是钳制后的偏移（越界拖动会被拉回来）。
    """
    scaled_w, scaled_h = iw * scale, ih * scale
    if scaled_w <= cw:  # 比画布窄：水平居中，整宽可见
        x1, x2 = 0.0, float(iw)
        px = int((cw - scaled_w) / 2)
        ox = 0.0
    else:
        ox = min(max(ox, 0.0), iw - cw / scale)
        x1, x2 = ox, ox + cw / scale
        px = 0
    if scaled_h <= ch:
        y1, y2 = 0.0, float(ih)
        py = int((ch - scaled_h) / 2)
        oy = 0.0
    else:
        oy = min(max(oy, 0.0), ih - ch / scale)
        y1, y2 = oy, oy + ch / scale
        py = 0
    crop = (int(x1), int(y1), min(iw, int(x2) + 1), min(ih, int(y2) + 1))
    dw = max(1, int(round((crop[2] - crop[0]) * scale)))
    dh = max(1, int(round((crop[3] - crop[1]) * scale)))
    return crop, (dw, dh), (px, py), (ox, oy)


class ImageCanvas(tk.Canvas):
    """滚轮缩放 · 左键拖动平移 · 双击复位；可与另一块画布联动。"""

    def __init__(self, master, placeholder: str = "", **kw):
        super().__init__(master, bg="#26282c", highlightthickness=0, **kw)
        self._pil: Image.Image | None = None
        self._photo = None  # 必须持有引用，否则 Tk 会把图片回收掉
        self._placeholder = placeholder
        self._message: str | None = None
        self._scale: float | None = None  # None = 适配窗口
        self._ox = 0.0
        self._oy = 0.0
        self._peer: "ImageCanvas | None" = None
        self._syncing = False
        self._drag_anchor: tuple[int, int, float, float] | None = None
        self._render_job: str | None = None
        self._boxes: list | None = None  # 叠加标注框（图像坐标的 Box 列表）

        self.bind("<Configure>", self._on_configure)
        self.bind("<MouseWheel>", self._on_wheel)
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<B1-Motion>", self._on_drag)
        self.bind("<Double-Button-1>", lambda _e: self.reset_view())

    # ------------------------------------------------------------ 对外接口

    def link(self, other: "ImageCanvas") -> None:
        """与另一块画布联动缩放/平移（原图 | 译图 对照查看）。"""
        self._peer = other

    def set_image(
        self,
        img: Image.Image | None,
        reset_view: bool = True,
        overlay_boxes: list | None = None,
    ) -> None:
        """显示图片。overlay_boxes 是要叠加标注的 Box 列表（图像坐标）。

        标注以 Canvas 矢量矩形绘制、随视口换算——不复制底图，
        大图上开检测框预览不再多占一份整页内存。
        """
        self._pil = img
        self._message = None
        self._boxes = list(overlay_boxes) if overlay_boxes else None
        if reset_view:
            self._scale = None
            self._ox = self._oy = 0.0
        self._render()

    def show_message(self, text: str) -> None:
        """临时状态文字（如"正在加载页面…"）。"""
        self._pil = None
        self._message = text
        self._render()

    def reset_view(self) -> None:
        self._scale = None
        self._ox = self._oy = 0.0
        self._render()
        self._push_view()

    # ------------------------------------------------------------ 视图状态

    def _fit_scale(self) -> float:
        if self._pil is None:
            return 1.0
        cw = max(self.winfo_width() - 8, 1)
        ch = max(self.winfo_height() - 8, 1)
        return min(cw / self._pil.width, ch / self._pil.height, MAX_SCALE)

    def _current_scale(self) -> float:
        return self._scale if self._scale is not None else self._fit_scale()

    def _apply_view(self, scale: float | None, ox: float, oy: float) -> None:
        """接受联动画布同步过来的视图（不再回推，防止循环）。"""
        self._syncing = True
        try:
            self._scale, self._ox, self._oy = scale, ox, oy
            self._render()
        finally:
            self._syncing = False

    def _push_view(self) -> None:
        if self._peer is not None and not self._syncing:
            self._peer._apply_view(self._scale, self._ox, self._oy)

    # ------------------------------------------------------------ 交互

    def _on_wheel(self, event) -> None:
        if self._pil is None:
            return
        factor = 1.25 if event.delta > 0 else 0.8
        s0 = self._current_scale()
        s1 = min(max(s0 * factor, self._fit_scale()), MAX_SCALE)
        if abs(s1 - s0) < 1e-9:
            return
        # 让鼠标指着的图像点在缩放前后保持不动
        img_x = self._ox + event.x / s0
        img_y = self._oy + event.y / s0
        self._scale = s1
        self._ox = img_x - event.x / s1
        self._oy = img_y - event.y / s1
        self._render()
        self._push_view()

    def _on_press(self, event) -> None:
        self._drag_anchor = (event.x, event.y, self._ox, self._oy)

    def _on_drag(self, event) -> None:
        if self._pil is None or self._drag_anchor is None:
            return
        x0, y0, ox0, oy0 = self._drag_anchor
        s = self._current_scale()
        self._ox = ox0 - (event.x - x0) / s
        self._oy = oy0 - (event.y - y0) / s
        self._render()
        self._push_view()

    def _on_configure(self, _event) -> None:
        # 窗口拖拽会连发 Configure，去抖后只渲染最后一次
        if self._render_job is not None:
            self.after_cancel(self._render_job)
        self._render_job = self.after(50, self._render)

    # ------------------------------------------------------------ 渲染

    def _render(self) -> None:
        self._render_job = None
        if not self.winfo_exists():
            return
        self.delete("all")
        cw = max(self.winfo_width(), 1)
        ch = max(self.winfo_height(), 1)
        if self._pil is None:
            text = self._message or self._placeholder
            if text:
                self.create_text(
                    cw // 2, ch // 2, text=text, fill="#8a8f98",
                    font=("Microsoft YaHei UI", 11), justify="center",
                )
            return
        scale = self._current_scale()
        crop, (dw, dh), (px, py), (self._ox, self._oy) = compute_viewport(
            self._pil.width, self._pil.height, cw, ch, scale, self._ox, self._oy
        )
        piece = self._pil.crop(crop)
        resample = Image.NEAREST if scale > 2.0 else Image.BILINEAR
        piece = piece.resize((dw, dh), resample)
        self._photo = ImageTk.PhotoImage(piece)
        self.create_image(px, py, image=self._photo, anchor="nw")
        self._draw_overlay(crop, scale, px, py, cw, ch)
        if scale > self._fit_scale() + 1e-6:
            self.create_text(
                cw - 8, ch - 8, text=f"{scale * 100:.0f}%", fill="#9aa0a8",
                font=("Microsoft YaHei UI", 9), anchor="se",
            )

    def _draw_overlay(self, crop, scale: float, px: int, py: int, cw: int, ch: int) -> None:
        """把标注框按当前视口换算成画布坐标画出来（只画可见的）。"""
        if not self._boxes:
            return
        cx1, cy1 = crop[0], crop[1]
        for i, b in enumerate(self._boxes):
            x1 = px + (b.x - cx1) * scale
            y1 = py + (b.y - cy1) * scale
            x2 = px + (b.x + b.w - cx1) * scale
            y2 = py + (b.y + b.h - cy1) * scale
            if x2 < 0 or y2 < 0 or x1 > cw or y1 > ch:
                continue  # 完全在视口外
            self.create_rectangle(x1, y1, x2, y2, outline="#e63c3c", width=2)
            self.create_text(
                x1 + 4, y1 + 2, text=str(i + 1), fill="#e63c3c",
                font=("Microsoft YaHei UI", 9, "bold"), anchor="nw",
            )
