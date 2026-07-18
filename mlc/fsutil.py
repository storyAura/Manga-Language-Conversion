"""文件系统工具：原子写入与批量输出路径规划。

原子写：所有重要产物（图片 / PDF / JSON / 配置）都先写到同目录的
临时文件、fsync 落盘后再用 os.replace 原子替换到最终路径——
中途磁盘满、断电或进程被杀，旧文件要么完好、要么已是完整的新文件，
不会出现半截内容。

输出规划：批量任务开工前把所有输入登记为"保护名单"，
任何输出路径撞上名单（含大小写差异、硬链接）或撞上本批其他输出时
自动改名避让，保证原始输入绝不被覆盖、输出之间绝不互相覆盖。
"""
from __future__ import annotations

import os
import uuid
from pathlib import Path
from typing import Callable, Iterable

# 临时文件名标记：崩溃残留的临时文件靠它被输入收集器排除
TMP_MARK = ".mlc-tmp-"


def atomic_replace(path, write: Callable[[Path], None]) -> None:
    """把 write(tmp) 产出的临时文件原子提交到 path。

    write 负责完整写出并落盘（flush + fsync）；任何一步失败都会清理
    临时文件并原样保留旧的 path。
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.stem}{TMP_MARK}{uuid.uuid4().hex[:8]}{path.suffix}")
    try:
        write(tmp)
        os.replace(tmp, path)
    except BaseException:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise


def fsync_file(path) -> None:
    """把已写好的文件强制刷到磁盘（append 模式打开以拿到可写 fd）。"""
    with open(path, "ab") as f:
        os.fsync(f.fileno())


def write_text_atomic(path, text: str, encoding: str = "utf-8") -> None:
    """原子写文本文件（JSON sidecar / 配置文件用）。"""

    def _write(tmp: Path) -> None:
        with open(tmp, "w", encoding=encoding, newline="") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())

    atomic_replace(Path(path), _write)


def path_key(path) -> str:
    """路径的比较键：解析到绝对路径并按平台规范大小写（Windows 不区分）。"""
    p = Path(path)
    try:
        p = p.resolve()
    except OSError:
        p = p.absolute()
    return os.path.normcase(str(p))


def file_identity(path) -> tuple[int, int] | None:
    """已存在文件的物理身份 (st_dev, st_ino)，能识破硬链接；不存在返回 None。"""
    try:
        st = os.stat(path)
    except OSError:
        return None
    return (st.st_dev, st.st_ino)


def is_within(path, root) -> bool:
    """path 是否位于 root 目录内（含任意深度子层级）。"""
    try:
        p = Path(path).resolve()
        r = Path(root).resolve()
    except OSError:
        return False
    return p.is_relative_to(r)


class OutputPlanner:
    """批量任务的输出路径规划器。

    两条铁律：
    1. 输出路径绝不与任何输入文件重合（含大小写差异、硬链接同体）；
    2. 本批次内的输出之间绝不互相覆盖。
    冲突时先改成 ``名字.<tag>.后缀``（与单文件默认输出同款式），
    仍冲突就递增编号 ``名字.<tag>_2.后缀`` …
    """

    def __init__(self, sources: Iterable) -> None:
        sources = list(sources)
        self._protected_keys = {path_key(p) for p in sources}
        self._protected_ids = {
            ident for ident in (file_identity(p) for p in sources) if ident
        }
        self._taken: set[str] = set()

    def _conflicts(self, dst: Path) -> bool:
        key = path_key(dst)
        if key in self._taken or key in self._protected_keys:
            return True
        ident = file_identity(dst)  # 目标已存在时，可能是某个输入的硬链接
        return ident is not None and ident in self._protected_ids

    def claim(self, dst, tag: str) -> Path:
        """登记并返回一个保证安全的输出路径。"""
        dst = Path(dst)
        if not self._conflicts(dst):
            self._taken.add(path_key(dst))
            return dst
        base = dst.with_name(f"{dst.stem}.{tag}{dst.suffix}")
        cand = base
        n = 1
        while self._conflicts(cand):
            n += 1
            cand = base.with_name(f"{base.stem}_{n}{base.suffix}")
        self._taken.add(path_key(cand))
        return cand
