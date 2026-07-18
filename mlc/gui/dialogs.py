"""设置与安装对话框。

线程纪律：后台线程只往 queue 里放结果，所有 Tk 调用（控件更新、after、
messagebox）都发生在主线程的轮询回调里——从工作线程碰 Tk 对象在
窗口关闭竞态下会抛 TclError 甚至挂死。
"""
from __future__ import annotations

import queue
import threading
import tkinter as tk
from tkinter import messagebox, ttk
from typing import Callable

from ..config import LLMConfig
from ..i18n import t
from ..translate.llm import LLM_PRESETS


class InstallDialog(tk.Toplevel):
    """OCR 引擎自动安装窗口：后台跑 pip，实时滚动显示安装日志，可取消。"""

    def __init__(
        self,
        master: tk.Misc,
        engine: str,
        on_done: Callable[[bool, str], None],
    ) -> None:
        super().__init__(master)
        self.title(t("installing_title", engine=engine))
        self.geometry("640x380")
        self.transient(master)
        self.grab_set()
        self.protocol("WM_DELETE_WINDOW", self._on_close_attempt)
        self._running = True
        self._on_done = on_done
        self._queue: queue.Queue = queue.Queue()
        self._cancel = threading.Event()

        ttk.Label(self, padding=(10, 8, 10, 0), text=t("installing_note")).pack(anchor="w")
        wrap = ttk.Frame(self, padding=10)
        wrap.pack(fill="both", expand=True)
        self.text = tk.Text(wrap, height=12, state="disabled", wrap="none",
                            background="#1f2124", foreground="#c9d1d9")
        scroll = ttk.Scrollbar(wrap, command=self.text.yview)
        self.text.configure(yscrollcommand=scroll.set)
        self.text.pack(side="left", fill="both", expand=True)
        scroll.pack(side="left", fill="y")
        self.bar = ttk.Progressbar(self, mode="indeterminate")
        self.bar.pack(fill="x", padx=10, pady=(0, 6))
        self.bar.start(12)
        self.cancel_btn = ttk.Button(
            self, text=t("install_cancel_btn"), command=self._request_cancel
        )
        self.cancel_btn.pack(pady=(0, 10))

        threading.Thread(target=self._work, args=(engine,), daemon=True).start()
        self.after(100, self._poll)

    def _work(self, engine: str) -> None:
        from ..installer import InstallError, install_engine

        try:
            install_engine(
                engine,
                on_line=lambda line: self._queue.put(("line", line)),
                cancel=self._cancel,
            )
            self._queue.put(("done", True, ""))
        except InstallError as e:
            self._queue.put(("done", False, str(e)))
        except Exception as e:  # pip 环境类未知异常也要反馈
            self._queue.put(("done", False, str(e)))

    def _request_cancel(self) -> None:
        self._cancel.set()  # pip 子进程会被终止并回收
        self.cancel_btn.configure(state="disabled")
        self._append(t("install_cancelling"))

    def _poll(self) -> None:
        if not self.winfo_exists():
            return
        try:
            while True:
                event = self._queue.get_nowait()
                if event[0] == "line":
                    self._append(event[1])
                else:
                    _, success, error = event
                    self._running = False
                    self.bar.stop()
                    self.grab_release()
                    self.destroy()
                    self._on_done(success, error)
                    return
        except queue.Empty:
            pass
        self.after(100, self._poll)

    def _append(self, line: str) -> None:
        self.text.configure(state="normal")
        self.text.insert("end", line + "\n")
        if int(self.text.index("end-1c").split(".")[0]) > 500:
            self.text.delete("1.0", "2.0")  # 只保留最近 500 行日志
        self.text.see("end")
        self.text.configure(state="disabled")

    def _on_close_attempt(self) -> None:
        if self._running:
            # 关窗视为请求取消：pip 停止并回收后窗口自动关闭
            self._request_cancel()
            return
        self.destroy()


class LLMDialog(tk.Toplevel):
    """配置 LLM 翻译：预设 / 接口地址 / 模型 / 内容类型 / 密钥。

    密钥只写不读：保存过之后再打开对话框输入框为空（留空 = 保持原密钥），
    界面上永远不回显已保存的密钥。接口风格、环境变量名等高级项不再露出
    （auto 自动判断；环境变量 MLC_LLM_API_KEY 依旧优先生效）。
    """

    def __init__(self, master: tk.Misc, llm: LLMConfig) -> None:
        super().__init__(master)
        self.title(t("llm_title"))
        self.resizable(False, False)
        self.transient(master)
        self.grab_set()
        self.result: LLMConfig | None = None
        self._llm = llm  # 未在界面露出的字段（接口风格/环境变量名/温度）原样保留

        frame = ttk.Frame(self, padding=14)
        frame.grid(sticky="nsew")

        ttk.Label(frame, text=t("llm_preset")).grid(row=0, column=0, sticky="w", pady=3)
        self.preset = ttk.Combobox(
            frame, values=list(LLM_PRESETS), state="readonly", width=38
        )
        self.preset.grid(row=0, column=1, pady=3)
        self.preset.bind("<<ComboboxSelected>>", self._apply_preset)

        self.base_url = self._entry(frame, 1, t("llm_base_url"), llm.base_url)
        self.model = self._entry(frame, 2, t("llm_model"), llm.model)

        from ..translate.llm import LLM_MODES

        ttk.Label(frame, text=t("llm_mode")).grid(row=3, column=0, sticky="w", pady=3)
        mode_labels = {m: t(f"llm_mode_{m}") for m in LLM_MODES}
        self._mode_by_label = {v: k for k, v in mode_labels.items()}
        self.mode = ttk.Combobox(
            frame, values=list(mode_labels.values()), state="readonly", width=38
        )
        self.mode.set(mode_labels.get(llm.mode, mode_labels["manga"]))
        self.mode.grid(row=3, column=1, pady=3)

        key_label = t("llm_key_saved") if llm.api_key else t("llm_key")
        self.key = self._entry(frame, 4, key_label, "", show="*")

        ttk.Label(frame, foreground="#777", justify="left", text=t("llm_note")).grid(
            row=5, column=0, columnspan=2, sticky="w", pady=(6, 8)
        )

        buttons = ttk.Frame(frame)
        buttons.grid(row=6, column=0, columnspan=2, sticky="e")
        self.test_btn = ttk.Button(buttons, text=t("llm_test"), command=self._test)
        self.test_btn.pack(side="left", padx=4)
        ttk.Button(buttons, text=t("llm_cancel"), command=self.destroy).pack(side="left", padx=4)
        ttk.Button(buttons, text=t("llm_save"), command=self._save).pack(side="left", padx=4)

    def _entry(self, frame, row: int, label: str, value: str, show: str | None = None):
        ttk.Label(frame, text=label).grid(row=row, column=0, sticky="w", pady=3)
        var = tk.StringVar(value=value or "")
        entry = ttk.Entry(frame, textvariable=var, width=40)
        if show:
            entry.configure(show=show)
        entry.grid(row=row, column=1, pady=3)
        return var

    def _apply_preset(self, _event=None) -> None:
        preset = LLM_PRESETS.get(self.preset.get())
        if preset:
            self.base_url.set(preset["base_url"])
            self.model.set(preset["model"])

    def _collect(self) -> LLMConfig:
        typed_key = self.key.get().strip()
        return LLMConfig(
            api_style=self._llm.api_style,
            base_url=self.base_url.get().strip(),
            model=self.model.get().strip(),
            api_key_env=self._llm.api_key_env or "MLC_LLM_API_KEY",
            # 输入框留空 = 保持已保存的密钥不变（永不回显）
            api_key=typed_key or self._llm.api_key,
            temperature=self._llm.temperature,
            mode=self._mode_by_label.get(self.mode.get(), "manga"),
        )

    def _test(self) -> None:
        cfg = self._collect()
        self.test_btn.configure(state="disabled", text=t("llm_testing"))
        result_q: queue.Queue = queue.Queue()

        def work() -> None:
            from ..translate.base import TranslateError
            from ..translate.llm import LLMTranslator

            try:
                result = LLMTranslator(cfg).translate(["hello"], "en", "zh")
                outcome = ("ok", t("llm_ok", result=result[0]))
            except TranslateError as e:
                outcome = ("err", str(e))
            except Exception as e:  # 连接类未知异常也要反馈给用户
                outcome = ("err", t("llm_conn_failed", msg=e))
            result_q.put(outcome)  # 只写队列；对话框可能已被关掉，不碰任何 Tk 对象

        threading.Thread(target=work, daemon=True).start()
        self._poll_test(result_q)

    def _poll_test(self, result_q: queue.Queue) -> None:
        if not self.winfo_exists():
            return  # 对话框已关闭：结果直接丢弃
        try:
            outcome = result_q.get_nowait()
        except queue.Empty:
            self.after(120, lambda: self._poll_test(result_q))
            return
        self._test_done(outcome)

    def _test_done(self, outcome: tuple[str, str]) -> None:
        if not self.winfo_exists():
            return
        self.test_btn.configure(state="normal", text=t("llm_test"))
        kind, text = outcome
        if kind == "ok":
            messagebox.showinfo(t("llm_test"), text, parent=self)
        else:
            messagebox.showerror(t("llm_test"), text, parent=self)

    def _save(self) -> None:
        self.result = self._collect()
        self.destroy()
