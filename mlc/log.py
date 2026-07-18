"""统一日志入口：全项目共用 "mlc" 这个根 logger。"""
from __future__ import annotations

import logging


def get_logger(name: str = "mlc") -> logging.Logger:
    root = logging.getLogger("mlc")
    if not root.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("[%(levelname)s] %(message)s"))
        root.addHandler(handler)
        root.setLevel(logging.INFO)
    if name == "mlc" or name.startswith("mlc."):
        return logging.getLogger(name)
    return logging.getLogger(f"mlc.{name}")


def set_verbose(verbose: bool) -> None:
    logging.getLogger("mlc").setLevel(logging.DEBUG if verbose else logging.INFO)
