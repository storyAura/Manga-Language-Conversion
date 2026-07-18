"""fsutil：原子写入与输出路径规划的回归测试。"""
from pathlib import Path

import pytest

from mlc import fsutil


def test_atomic_replace_failure_keeps_old_file(tmp_path):
    """写入中途失败：旧文件必须原样保留，临时文件必须被清理。"""
    target = tmp_path / "out.png"
    target.write_bytes(b"VALID_OLD_OUTPUT")

    def bad_write(tmp: Path) -> None:
        tmp.write_bytes(b"PARTIAL")  # 模拟写了一半
        raise OSError("simulated disk failure")

    with pytest.raises(OSError, match="simulated"):
        fsutil.atomic_replace(target, bad_write)
    assert target.read_bytes() == b"VALID_OLD_OUTPUT"
    leftovers = [p for p in tmp_path.iterdir() if fsutil.TMP_MARK in p.name]
    assert leftovers == []


def test_atomic_replace_commits_new_content(tmp_path):
    target = tmp_path / "out.txt"
    target.write_bytes(b"old")
    fsutil.atomic_replace(target, lambda tmp: tmp.write_bytes(b"new"))
    assert target.read_bytes() == b"new"


def test_write_text_atomic_creates_parents(tmp_path):
    target = tmp_path / "deep" / "nested" / "cfg.json"
    fsutil.write_text_atomic(target, '{"a": 1}')
    assert target.read_text("utf-8") == '{"a": 1}'


def test_planner_protects_sources_and_dedupes(tmp_path):
    src_a = tmp_path / "page.png"
    src_b = tmp_path / "page.zh.png"
    src_a.write_bytes(b"a")
    src_b.write_bytes(b"b")
    planner = fsutil.OutputPlanner([src_a, src_b])

    # page.png 的输出撞上自己 → 先试 page.zh.png（也是输入）→ 编号避让
    out1 = planner.claim(tmp_path / "page.png", "zh")
    assert out1 not in (src_a, src_b)
    # page.zh.png 的输出撞上自己 → page.zh.zh.png
    out2 = planner.claim(tmp_path / "page.zh.png", "zh")
    assert out2 == tmp_path / "page.zh.zh.png"
    # 同一个目标被申请两次 → 第二次自动换名
    dup1 = planner.claim(tmp_path / "same.png", "zh")
    dup2 = planner.claim(tmp_path / "same.png", "zh")
    assert dup1 != dup2


import os


@pytest.mark.skipif(os.name != "nt", reason="Windows 文件系统才不区分大小写")
def test_planner_is_case_insensitive_on_windows(tmp_path):
    src = tmp_path / "Page.PNG"
    src.write_bytes(b"x")
    planner = fsutil.OutputPlanner([src])
    out = planner.claim(tmp_path / "page.png", "zh")
    # Windows 文件系统不区分大小写：page.png 与 Page.PNG 是同一文件，必须避让
    assert fsutil.path_key(out) != fsutil.path_key(src)


def test_is_within(tmp_path):
    inner = tmp_path / "book" / "out" / "a.png"
    assert fsutil.is_within(inner, tmp_path / "book")
    assert fsutil.is_within(inner, tmp_path / "book" / "out")
    assert not fsutil.is_within(tmp_path / "book" / "a.png", tmp_path / "book" / "out")
