# Manga Language Conversion (MLC)

[中文](README.md) | **English** | [日本語](README.ja.md)

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

A manga translation tool: detects text on manga pages, translates it, covers the
original text, and typesets the translation back in place following the target
language's conventions.

```
Page ──▶ Detect text ──▶ OCR ──▶ Translate ──▶ Cover original ──▶ Typeset ──▶ Result
```

## GUI Preview

<p align="center">
  <img src="sample/readme/mlc_gui_zh_to_en.png" alt="MLC translating a Chinese manga page into English" width="100%">
</p>
<p align="center"><sub>Real manga, Chinese → English: linked original and translated panes</sub></p>

| Chinese → Japanese | Chinese → Korean |
|:---:|:---:|
| ![Chinese manga translated into Japanese](sample/readme/mlc_gui_zh_to_ja.png) | ![Chinese manga translated into Korean](sample/readme/mlc_gui_zh_to_ko.png) |
| **English → Chinese (dark background)** | **Text-region overlay** |
| ![Bright English text on a dark background translated into Chinese](sample/readme/mlc_gui_en_to_zh.png) | ![Chinese to Korean translation with detected text regions shown](sample/readme/mlc_gui_zh_to_ko_detection.png) |

## Features

- **Languages**: Japanese / Simplified Chinese / English / Korean, any direction; **switchable UI language** (中文 / English / 日本語, defaults to Chinese)
- **Layout-aware**: detects vertical Japanese text; typesets output per target-language convention (Japanese vertical — wide flat boxes automatically fall back to horizontal; Chinese follows the source direction; English/Korean horizontal); font size auto-fits each bubble
- **Inputs**: single images (png/jpg/webp/bmp), whole folders (directory structure preserved), and PDFs (translated page by page, then rebuilt as a PDF)
- **GUI**: side-by-side preview (original | translated) with **wheel zoom / drag pan / double-click reset, both panes linked**, detection-box overlay, single-page test translate, one-click batch export; tall webtoon pages stay smooth because only the visible viewport is rendered
- **Batch export**: defaults to `<app folder>/导出/<date>/` and opens the folder when done — no folder picker every time
- **CLI** for scripted batch processing
- **Translation**: free by default (Bing → Google → MyMemory with automatic failover, no API key needed); optional LLM backend (DeepSeek / Qwen / Kimi / OpenAI / Claude, etc.) that translates a whole page in context for consistent pronouns and tone
- **Pluggable OCR**: manga-ocr (best for Japanese manga) / PaddleOCR (zh·en·ko·ja, plus a **high-accuracy profile**) / Tesseract (fallback); missing engines can be **installed with one click** from the GUI
- **Inverse-text support**: bright text on dark backgrounds (terminal-style panels, night scenes) is detected automatically and covered back to the dark base

## Install

Requires Python 3.9+ (on Windows use the [python.org](https://www.python.org/downloads/) installer, which bundles tkinter).

```bash
# 1. Core dependencies
pip install -r requirements.txt

# 2. OCR engines (install at least one; or skip — the GUI offers one-click install)
python -m mlc install mangaocr   # best for Japanese manga (pulls PyTorch, ~2 GB)
python -m mlc install paddle     # general zh/en/ko/ja (~700 MB)

# 3. (optional) install as a CLI tool so the `mlc` command works anywhere
pip install -e .
```

Then run the self-check to verify dependencies, OCR engines, translation
services and fonts:

```bash
python -m mlc doctor
```

> **manga-ocr model download**: the first run downloads a ~450 MB model from
> HuggingFace. If the download fails, MLC retries via a mirror automatically;
> you can also set `HF_ENDPOINT=https://hf-mirror.com` manually.

## Quick Start

### GUI (recommended for first-time use)

```bash
python -m mlc          # or: python -m mlc gui
```

On Windows you can also **double-click `StartMLC.bat`** in the project root
(extra arguments pass through, e.g. `StartMLC.bat doctor`).

1. Load pages via "Add Images / Add Folder / Add PDF"
2. Pick source and target languages (if the required OCR engine is missing, a one-click installer dialog appears)
3. Select a page and hit **"Translate This Page"** — compare panes side by side; red boxes show detected regions; zoom in with the wheel to proofread
4. Hit **"Translate All & Export"** — files go to `<app folder>/导出/<today>/` and the folder opens automatically; the "Open Export Folder" button works any time
5. Switch the UI language at the top right (中文 / English / 日本語) — applies instantly and is remembered

### CLI

```bash
# Single image: writes page01.zh.png next to the input
python -m mlc translate page01.png -s ja -t zh

# Whole folder (recursive, structure preserved): outputs to <folder>_MLC_zh/
python -m mlc translate ./manga -s ja -t zh

# PDF: translated page by page, rebuilt as a PDF
python -m mlc translate volume1.pdf -s ja -t zh

# Common options
python -m mlc translate ./dir -s ja -t en \
    -o ./out \
    --translator llm \          # use an LLM backend
    --ocr paddle-server \       # high-accuracy OCR
    --direction horizontal \    # force horizontal typesetting
    --save-json                 # export OCR/translation JSON for proofreading

python -m mlc translate --help
python -m mlc langs
```

## LLM-assisted translation

The free services translate line by line; the LLM backend sends the **whole
page's bubbles in reading order** so pronouns, tone and context stay coherent —
recommended for serious work.

1. Get an API key for any OpenAI-compatible endpoint or Anthropic
2. Put the key in an environment variable (`MLC_LLM_API_KEY` by default; `OPENAI_API_KEY` / `ANTHROPIC_API_KEY` also work)
3. GUI: "LLM Settings" → pick a preset → Test → Save. CLI:

```bash
set MLC_LLM_API_KEY=sk-xxxx     # Windows (PowerShell: $env:MLC_LLM_API_KEY="sk-xxxx")
python -m mlc translate page.png -s ja -t zh --translator llm \
    --llm-base-url https://api.deepseek.com --llm-model deepseek-v4-flash
```

Built-in presets (brand names and model IDs are official identifiers and must not be translated):

| Preset | `base_url` | `model` |
|---|---|---|
| `DeepSeek` | `https://api.deepseek.com` | `deepseek-v4-flash` |
| `Qwen` | `https://dashscope.aliyuncs.com/compatible-mode/v1` | `qwen3.7-plus` |
| `Kimi` | `https://api.moonshot.cn/v1` | `kimi-k3` |
| `OpenAI` | `https://api.openai.com/v1` | `gpt-4o-mini` |
| `Anthropic Claude` | `https://api.anthropic.com` | `claude-opus-4-8` |

Any other OpenAI-compatible service (local Ollama, gateways, …) works — just
fill in its base_url / model.

## Packaging & sharing

Double-click **`BuildPackage.bat`** (or run `python tools/make_package.py`) to build
`dist/MLC_v<version>_<date>.zip` containing the source, launcher scripts,
samples, the three READMEs, and the MIT license. After extraction, run
`StartMLC.bat`; missing dependencies are installed with guidance.

## How it works

| Stage | Module | Notes |
|---|---|---|
| Detect | `mlc/core/detect.py` | Classical CV: adaptive binarization → fill-ratio filters for lines/frames/solid art → dilation → connected components; no ML model needed |
| OCR | `mlc/ocr/` | manga-ocr / PaddleOCR / Tesseract behind one interface, auto-selected per language; very large pages are downsampled for speed |
| Translate | `mlc/translate/` | free-service failover chain; whole-page LLM translation; caching + in-batch dedup |
| Cover | `mlc/core/inpaint.py` | on uniform bubbles the whole detection box is filled with the surrounding color (watertight — no ghosting), with bubble outlines exempted pixel-wise; text over artwork is repaired with Telea inpainting; polarity flips automatically for bright-on-dark text |
| Typeset | `mlc/core/render.py` | binary-search for the largest fitting font size; vertical right-to-left columns, rotated long-vowel/bracket glyphs, punctuation shifting, no-break-at-line-start rules |

Settings live in `~/.mlc/config.json` (GUI choices are remembered).

## FAQ

- **Missed / wrong detections**: try PaddleOCR (`--ocr paddle`) or the high-accuracy profile (`--ocr paddle-server`); thresholds live in `DetectParams` in `mlc/core/detect.py`.
- **Google Translate unreachable**: the default chain skips it automatically (Bing/MyMemory); with a proxy all three work.
- **PDF output too large**: pages are re-rendered as images; lower `--pdf-dpi` (default 200).
- **Don't like the font**: pass `--font path.ttf` or set one in the config.
- **Proofreading**: `--save-json` exports each page's recognized text and translation.

## Known limitations (roadmap)

- Detection is classical CV; stylized SFX text over busy artwork may be missed — a deep-learning detector is planned
- No built-in "edit translation & re-render" editor yet (use `--save-json` for proofreading)

## License

Released under the [MIT License](LICENSE). Copyright (c) 2026 storyAura.

## Development

```bash
pip install -e .[dev]
python -m pytest tests -q        # unit tests (no network, no models)
python tools/make_sample.py      # generate synthetic test pages (JP / CN / dark)
python -m mlc translate sample/sample_ja.png -s ja -t zh   # end-to-end check
python tools/make_package.py     # build the distributable zip into dist/
```
