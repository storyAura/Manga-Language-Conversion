"""把 MLC 打包成可分发的 zip（源码 + 启动脚本 + 示例 + 三语文档）。

用法：python tools/make_package.py  （或双击 BuildPackage.bat）
产物：dist/MLC_v{版本}_{日期}.zip，解压后双击 StartMLC.bat 即可使用。
"""
from __future__ import annotations

import sys
import time
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mlc import __version__  # noqa: E402

INCLUDE_DIRS = ("mlc", "tools", "tests", "sample/readme")
INCLUDE_FILES = (
    "README.md",
    "README.en.md",
    "README.ja.md",
    "LICENSE",
    "requirements.txt",
    "requirements-ocr.txt",
    "pyproject.toml",
    "StartMLC.bat",
    "BuildPackage.bat",
    ".gitignore",
    "CLAUDE.md",
)
# 示例只带"输入"素材，不带翻译产物
SAMPLE_KEEP = ("sample_ja.png", "sample_ja.pdf", "sample_zh.png", "sample_dark.png")
EXCLUDE_DIR_NAMES = {"__pycache__", ".pytest_cache", ".git", "dist", "导出"}


def build(root: Path, dist_dir: Path) -> Path:
    """打包 root 下的项目文件，返回生成的 zip 路径。"""
    dist_dir.mkdir(parents=True, exist_ok=True)
    out = dist_dir / f"MLC_v{__version__}_{time.strftime('%Y%m%d')}.zip"

    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:

        def add(path: Path, arcname: str) -> None:
            zf.write(path, f"MLC/{arcname}")

        for dirname in INCLUDE_DIRS:
            base = root / dirname
            if not base.is_dir():
                continue
            for path in sorted(base.rglob("*")):
                if not path.is_file():
                    continue
                if any(part in EXCLUDE_DIR_NAMES for part in path.parts):
                    continue
                if path.suffix == ".pyc":
                    continue
                add(path, path.relative_to(root).as_posix())

        for filename in INCLUDE_FILES:
            path = root / filename
            if path.is_file():
                add(path, filename)

        for filename in SAMPLE_KEEP:
            path = root / "sample" / filename
            if path.is_file():
                add(path, f"sample/{filename}")

    return out


def main() -> int:
    root = Path(__file__).resolve().parents[1]
    out = build(root, root / "dist")
    size_mb = out.stat().st_size / 1024 / 1024
    print(f"打包完成: {out}  ({size_mb:.1f} MB)")
    print("解压后运行 StartMLC.bat 即可（首次使用会引导安装 OCR 引擎）。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
