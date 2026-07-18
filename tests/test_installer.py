import pytest

import mlc.installer as installer_mod
import mlc.ocr as ocr_mod
from mlc.installer import InstallError, install_engine
from mlc.ocr import OcrEngineMissing, resolve_engine


def test_resolve_engine_missing_reports_installable(monkeypatch):
    monkeypatch.setattr(ocr_mod, "engine_available", lambda name: False)
    with pytest.raises(OcrEngineMissing) as exc_info:
        resolve_engine("auto", "zh")
    exc = exc_info.value
    assert exc.lang == "zh"
    assert exc.candidates == ["paddle"]  # zh 的优先级里可自动安装的只有 paddle
    assert "python -m mlc install paddle" in str(exc)


def test_resolve_engine_ja_prefers_mangaocr(monkeypatch):
    monkeypatch.setattr(ocr_mod, "engine_available", lambda name: False)
    with pytest.raises(OcrEngineMissing) as exc_info:
        resolve_engine("auto", "ja")
    assert exc_info.value.candidates == ["mangaocr", "paddle"]


def test_resolve_engine_explicit_missing(monkeypatch):
    monkeypatch.setattr(ocr_mod, "engine_available", lambda name: False)
    with pytest.raises(OcrEngineMissing) as exc_info:
        resolve_engine("paddle", "zh")
    assert exc_info.value.candidates == ["paddle"]
    # 高精度档缺失时，自动安装目标同样是 paddle 包
    with pytest.raises(OcrEngineMissing) as exc_info:
        resolve_engine("paddle-server", "zh")
    assert exc_info.value.candidates == ["paddle"]
    # tesseract 装的是系统程序，不支持自动安装
    with pytest.raises(OcrEngineMissing) as exc_info:
        resolve_engine("tesseract", "zh")
    assert exc_info.value.candidates == []


def test_paddle_server_engine_registered(monkeypatch):
    monkeypatch.setattr(ocr_mod, "engine_available", lambda name: True)
    engine = ocr_mod.create_engine("paddle-server")
    assert engine.profile == "server"
    assert ocr_mod.create_engine("paddle").profile == "mobile"


def test_rescale_regions_maps_back_to_original():
    from mlc.core.types import Box, TextRegion
    from mlc.ocr.paddle_engine import rescale_regions

    small = [TextRegion(box=Box(10, 20, 30, 40), text="x")]
    back = rescale_regions(small, inv=2.0, width=500, height=500)
    b = back[0].box
    assert (b.x, b.y, b.w, b.h) == (20, 40, 60, 80)
    # 放大后超出原图边界要被裁剪
    edge = [TextRegion(box=Box(240, 240, 20, 20), text="y")]
    clipped = rescale_regions(edge, inv=2.0, width=500, height=490)[0].box
    assert clipped.x2 <= 500 and clipped.y2 <= 490


def test_install_engine_rejects_unknown():
    with pytest.raises(InstallError):
        install_engine("tesseract")
    with pytest.raises(InstallError):
        install_engine("nope")


class _FakeStdout:
    def __init__(self, lines):
        self._it = iter(lines)

    def __iter__(self):
        return self._it

    def close(self):
        pass


class FakePopen:
    def __init__(self, lines, code):
        self.stdout = _FakeStdout(lines)
        self._code = code

    def wait(self, timeout=None):
        return self._code

    def poll(self):
        return self._code

    def terminate(self):
        pass

    def kill(self):
        pass


def test_install_engine_pip_failure(monkeypatch):
    monkeypatch.setattr(
        installer_mod.subprocess, "Popen",
        lambda *a, **k: FakePopen(["Collecting paddleocr\n", "ERROR: boom\n"], 1),
    )
    lines = []
    with pytest.raises(InstallError, match="退出码 1"):
        install_engine("paddle", lines.append)
    assert any("ERROR: boom" in line for line in lines)


def test_install_cancel_aborts_with_error(monkeypatch):
    """取消事件已置位：安装立即以 InstallError 中止（S2-09 回归）。"""
    import threading

    monkeypatch.setattr(
        installer_mod.subprocess, "Popen",
        lambda *a, **k: FakePopen(["Collecting…\n"] * 5, 0),
    )
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(InstallError, match="取消"):
        install_engine("paddle", lambda _l: None, cancel=cancel)


def test_install_engine_success_verifies_availability(monkeypatch):
    monkeypatch.setattr(
        installer_mod.subprocess, "Popen",
        lambda *a, **k: FakePopen(["Successfully installed paddleocr\n"], 0),
    )
    monkeypatch.setattr(ocr_mod, "engine_available", lambda name: True)
    lines = []
    install_engine("paddle", lines.append)
    assert any("安装完成" in line for line in lines)

    # 装完仍不可用（例如装错环境）必须报错，而不是假装成功
    monkeypatch.setattr(ocr_mod, "engine_available", lambda name: False)
    with pytest.raises(InstallError, match="仍不可用"):
        install_engine("paddle", lines.append)
