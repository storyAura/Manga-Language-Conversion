import zipfile
from pathlib import Path

from mlc.config import app_root, default_export_dir
from tools.make_package import build


def test_default_export_dir_under_app_root():
    out = default_export_dir("2026-01-02")
    assert out == app_root() / "导出" / "2026-01-02"
    assert (app_root() / "mlc").is_dir()  # app_root 指向源码目录


def test_package_build(tmp_path):
    root = Path(__file__).resolve().parents[1]
    out = build(root, tmp_path)
    assert out.exists() and out.suffix == ".zip"
    with zipfile.ZipFile(out) as zf:
        names = zf.namelist()
    assert "MLC/mlc/__init__.py" in names
    assert "MLC/StartMLC.bat" in names
    assert "MLC/BuildPackage.bat" in names
    assert "MLC/启动MLC.bat" not in names
    assert "MLC/打包.bat" not in names
    assert "MLC/README.md" in names and "MLC/README.en.md" in names
    assert "MLC/LICENSE" in names
    assert "MLC/sample/sample_ja.png" in names
    assert "MLC/sample/readme/mlc_gui_zh_to_en.png" in names
    assert not any("__pycache__" in n for n in names)
    assert not any(n.endswith(".pyc") for n in names)
    assert not any("/导出/" in n for n in names)
