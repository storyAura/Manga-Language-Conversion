"""OCR 引擎的自动安装：调用当前 Python 环境的 pip，输出逐行回调给界面/终端。

pip 子进程受控：支持取消（终止进程树里的 pip）、总超时和"长时间无输出"
超时（网络黑洞时不再永远挂着），任何退出路径都会回收子进程句柄。
"""
from __future__ import annotations

import importlib
import queue
import subprocess
import sys
import threading
import time
from typing import Callable, Optional

from .log import get_logger

log = get_logger(__name__)

# 支持一键安装的引擎 -> pip 包
ENGINE_PACKAGES: dict[str, list[str]] = {
    "mangaocr": ["manga-ocr"],
    "paddle": ["paddlepaddle", "paddleocr"],
}
ENGINE_SIZE_HINT = {
    "mangaocr": "约 2GB（含 PyTorch）",
    "paddle": "约 700MB",
}

# 模型包体积大、网慢时下载确实要很久；但只要 pip 还在打进度就不算卡死
_TOTAL_TIMEOUT = 3600.0   # 整体上限 1 小时
_IDLE_TIMEOUT = 300.0     # 连续 5 分钟毫无输出视为卡死


class InstallError(RuntimeError):
    """自动安装失败。"""


def pip_install(
    packages: list[str],
    on_line: Callable[[str], None],
    cancel: Optional[threading.Event] = None,
) -> None:
    """在当前解释器环境执行 pip install，逐行转发输出。

    cancel 置位、总超时或长时间无输出都会终止 pip 并抛 InstallError；
    无论哪条路径退出，子进程都会被回收，不留孤儿 pip 继续改动环境。
    """
    cmd = [sys.executable, "-m", "pip", "install", *packages]
    creationflags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=creationflags,
        )
    except OSError as e:
        raise InstallError(f"无法启动 pip：{e}") from e
    assert proc.stdout is not None

    lines: queue.Queue = queue.Queue()

    def _reader() -> None:  # readline 没法带超时，用专职线程读、主循环限时取
        try:
            for line in proc.stdout:
                lines.put(line)
        except (OSError, ValueError):
            pass
        finally:
            lines.put(None)

    threading.Thread(target=_reader, daemon=True).start()
    deadline = time.monotonic() + _TOTAL_TIMEOUT
    last_output = time.monotonic()
    code: int | None = None
    try:
        while True:
            if cancel is not None and cancel.is_set():
                raise InstallError("安装已取消")
            now = time.monotonic()
            if now > deadline:
                raise InstallError(f"安装超时（超过 {int(_TOTAL_TIMEOUT)} 秒），已中止")
            if now - last_output > _IDLE_TIMEOUT:
                raise InstallError(
                    f"pip 连续 {int(_IDLE_TIMEOUT)} 秒没有输出（网络卡死？），已中止"
                )
            try:
                line = lines.get(timeout=0.3)
            except queue.Empty:
                continue
            if line is None:
                break
            last_output = time.monotonic()
            on_line(line.rstrip())
        code = proc.wait()
    finally:
        if proc.poll() is None:  # 取消/超时路径：把还在跑的 pip 收掉
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
        try:
            proc.stdout.close()
        except OSError:
            pass
    if code != 0:
        raise InstallError(f"pip 安装失败（退出码 {code}），日志见上方")


def install_engine(
    name: str,
    on_line: Optional[Callable[[str], None]] = None,
    cancel: Optional[threading.Event] = None,
) -> None:
    """安装一个 OCR 引擎并确认可用。失败抛 InstallError。"""
    packages = ENGINE_PACKAGES.get(name)
    if not packages:
        raise InstallError(
            f"引擎 {name!r} 不支持自动安装（可选：{' / '.join(ENGINE_PACKAGES)}）"
        )
    emit = on_line or (lambda _line: None)
    emit(f"$ {sys.executable} -m pip install {' '.join(packages)}")
    pip_install(packages, emit, cancel=cancel)
    importlib.invalidate_caches()  # 让 find_spec 立刻看到刚装进来的包
    from .ocr import engine_available

    if not engine_available(name):
        raise InstallError("安装完成但引擎仍不可用，请重启 MLC 后再试")
    emit("安装完成，引擎已可用。")
