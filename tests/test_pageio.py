from pathlib import Path

import pytest
from PIL import Image

from mlc import pageio


def test_natural_sort_order(tmp_path):
    for name in ("p10.png", "p2.png", "p1.png"):
        Image.new("RGB", (10, 10)).save(tmp_path / name)
    files = pageio.collect_inputs(tmp_path)
    assert [f.name for f in files] == ["p1.png", "p2.png", "p10.png"]


def test_collect_skips_other_files(tmp_path):
    Image.new("RGB", (10, 10)).save(tmp_path / "a.png")
    (tmp_path / "note.txt").write_text("x")
    files = pageio.collect_inputs(tmp_path)
    assert [f.name for f in files] == ["a.png"]


def test_apply_format():
    assert pageio.apply_format(Path("a/b.webp"), "png") == Path("a/b.png")
    assert pageio.apply_format(Path("a/b.webp"), "keep") == Path("a/b.webp")


def test_pdf_round_trip(tmp_path):
    pytest.importorskip("fitz")
    pages = [Image.new("RGB", (400, 600), c) for c in ("white", "gray")]
    pdf_path = tmp_path / "out.pdf"
    pageio.save_pdf(pages, pdf_path, dpi=100)
    assert pageio.pdf_page_count(pdf_path) == 2
    loaded = list(pageio.iter_pdf_pages(pdf_path, dpi=100))
    assert len(loaded) == 2
    index, img = loaded[0]
    assert index == 0
    # 相同 dpi 读回时尺寸应基本一致（允许 ±2 像素取整误差）
    assert abs(img.width - 400) <= 2 and abs(img.height - 600) <= 2


def test_load_image_missing_raises(tmp_path):
    with pytest.raises(OSError):
        pageio.load_image(tmp_path / "nope.png")


def test_load_image_error_type_is_specific(tmp_path):
    """坏图抛 ImageLoadError（批量可跳过），它同时仍是 OSError（CLI 可捕获）。"""
    bad = tmp_path / "bad.png"
    bad.write_bytes(b"not an image")
    with pytest.raises(pageio.ImageLoadError):
        pageio.load_image(bad)
    assert issubclass(pageio.ImageLoadError, OSError)


def test_save_image_failure_keeps_old_file(tmp_path, monkeypatch):
    """编码/写盘失败：已有输出必须原样保留，不留半截文件（S1-01 回归）。"""
    target = tmp_path / "out.png"
    target.write_bytes(b"VALID_OLD_OUTPUT")

    def boom(self, fp, *a, **kw):
        fp.write(b"PARTIAL")
        raise OSError("simulated disk failure")

    monkeypatch.setattr(Image.Image, "save", boom)
    with pytest.raises(OSError, match="simulated"):
        pageio.save_image(Image.new("RGB", (8, 8)), target)
    assert target.read_bytes() == b"VALID_OLD_OUTPUT"


def test_save_image_rejects_missing_or_unknown_suffix(tmp_path):
    img = Image.new("RGB", (8, 8))
    with pytest.raises(OSError, match="后缀"):
        pageio.save_image(img, tmp_path / "noext")
    with pytest.raises(OSError, match="不支持"):
        pageio.save_image(img, tmp_path / "weird.xyz")


def test_clamp_dpi():
    assert pageio.clamp_dpi(200) == 200
    assert pageio.clamp_dpi(0) == pageio.MIN_PDF_DPI
    assert pageio.clamp_dpi(-5) == pageio.MIN_PDF_DPI
    assert pageio.clamp_dpi(999999) == pageio.MAX_PDF_DPI
    assert pageio.clamp_dpi("garbage") == 200
    assert pageio.clamp_dpi(None) == 200


def test_pdf_writer_discard_leaves_nothing(tmp_path):
    pytest.importorskip("fitz")
    out = tmp_path / "cancelled.pdf"
    writer = pageio.PdfWriter(out, dpi=100)
    writer.add_page(Image.new("RGB", (100, 100), "white"))
    writer.close(commit=False)  # 任务被取消：丢弃
    assert not out.exists()


def test_collect_inputs_skips_tmp_leftovers(tmp_path):
    from mlc import fsutil

    Image.new("RGB", (10, 10)).save(tmp_path / "a.png")
    (tmp_path / f"a{fsutil.TMP_MARK}deadbeef.png").write_bytes(b"leftover")
    files = pageio.collect_inputs(tmp_path)
    assert [f.name for f in files] == ["a.png"]
