# Manga Language Conversion (MLC)

**中文** | [English](README.en.md) | [日本語](README.ja.md)

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

漫画多语言翻译工具：自动识别漫画页面上的文字，翻译后覆盖原文、按目标语言的排版习惯把译文植回原位。

```
原图 ──▶ 检测文字区域 ──▶ OCR 识别 ──▶ 翻译 ──▶ 覆盖原文 ──▶ 植入译文 ──▶ 成品
```

## 界面预览

<p align="center">
  <img src="sample/readme/mlc_gui_zh_to_en.png" alt="MLC 实际运行：中文漫画翻译为英文" width="100%">
</p>
<p align="center"><sub>真实漫画中文 → 英文：原图与译图双栏联动预览</sub></p>

| 中文 → 日文 | 中文 → 韩文 |
|:---:|:---:|
| ![中文漫画翻译为日文](sample/readme/mlc_gui_zh_to_ja.png) | ![中文漫画翻译为韩文](sample/readme/mlc_gui_zh_to_ko.png) |
| **英文 → 中文（深色背景）** | **文字区域检测框** |
| ![深色背景英文翻译为中文](sample/readme/mlc_gui_en_to_zh.png) | ![中文翻译为韩文并显示检测框](sample/readme/mlc_gui_zh_to_ko_detection.png) |

## 特性

- **语言**：日语 / 简体中文 / 英语 / 韩语 互译；**界面语言可切换**（中文 / English / 日本語，默认中文）
- **排版感知**：日文竖排自动识别；译文按目标语言习惯排版（译为日语竖排、宽扁框自动改横排、中文跟随原文方向、英韩横排），字号自动适配气泡大小
- **输入**：单张图片（png/jpg/webp/bmp）、整个文件夹（保持目录结构）、PDF（逐页翻译后重新合成 PDF）
- **GUI**：双栏对照预览（原图 | 译图，**滚轮缩放 / 拖动平移 / 双击复位，两栏联动**）、检测框可视化、单页试译、一键批量导出；长条漫画预览只渲染可见区域，不卡顿
- **批量导出**：默认输出到 `软件目录/导出/日期/`，完成后自动打开文件夹，无需每次选路径
- **CLI**：适合脚本化批量处理
- **翻译服务**：默认免费（Bing → Google → MyMemory 自动切换，无需密钥）；可接入 LLM（DeepSeek / 通义千问 / Kimi / OpenAI / Claude 等）获得整页上下文连贯的翻译
- **OCR 引擎可插拔**：manga-ocr（日语漫画专用）/ PaddleOCR（中英韩日通用，另有**高精度档**）/ Tesseract（兜底）；缺引擎时**一键自动安装**
- **深底亮字自适应**：黑底白字/绿字（终端风、夜景页）自动识别极性，覆盖时涂回深色底

## 安装

需要 Python 3.9+（Windows 推荐 [python.org](https://www.python.org/downloads/) 安装包，自带 tkinter）。

```bash
# 1. 核心依赖
pip install -r requirements.txt

# 2. OCR 引擎（至少装一个；直接启动 GUI 的话缺了会提示一键安装，可跳过这步）
python -m mlc install mangaocr   # 日语漫画，效果最佳（依赖 PyTorch，约 2GB）
python -m mlc install paddle     # 中/英/韩/日通用（约 700MB）

# 3.（可选）安装为命令行工具，之后可直接使用 mlc 命令
pip install -e .
```

装完跑一下自检，逐项确认依赖、OCR、翻译服务、字体是否就绪：

```bash
python -m mlc doctor
```

> **manga-ocr 模型下载**：首次运行会从 HuggingFace 下载约 450MB 模型。
> 如果下载失败，MLC 会自动改用国内镜像重试；也可以手动设置环境变量
> `HF_ENDPOINT=https://hf-mirror.com` 后重新运行。

## 快速开始

### 图形界面（推荐先用它试效果）

```bash
python -m mlc          # 或 python -m mlc gui
```

Windows 下也可以直接**双击项目根目录的 `StartMLC.bat`**（附加参数会透传，如 `StartMLC.bat doctor`）。

1. 「添加图片 / 添加文件夹 / 添加 PDF」载入页面
2. 选好源语言、目标语言（所选语言缺 OCR 引擎时会弹窗提示**一键自动安装**）
3. 在左侧列表选中一页，点 **「试译当前页」** —— 右侧对照查看效果，红框显示检测到的文字区域，滚轮可放大逐字核对
4. 满意后点 **「翻译全部并导出」** —— 自动输出到 `软件目录/导出/当天日期/` 并打开文件夹；也可随时点「打开导出目录」
5. 界面语言在右上角切换（中文 / English / 日本語），立即生效并记住选择

### 命令行

```bash
# 单张图片：输出 page01.zh.png 在同目录
python -m mlc translate page01.png -s ja -t zh

# 整个文件夹（递归，保持目录结构）：输出到 漫画目录_MLC_zh/
python -m mlc translate ./漫画目录 -s ja -t zh

# PDF：逐页翻译，重新合成 PDF
python -m mlc translate volume1.pdf -s ja -t zh

# 常用参数
python -m mlc translate ./目录 -s ja -t en \
    -o ./输出目录 \
    --translator llm \          # 用 LLM 翻译
    --ocr paddle-server \       # 高精度 OCR
    --direction horizontal \    # 强制横排
    --save-json                 # 导出识别/翻译结果 JSON（便于校对）

python -m mlc translate --help   # 查看全部参数
python -m mlc langs              # 支持的语言代码
```

## LLM 辅助翻译

免费服务逐句翻译；LLM 把**整页气泡按阅读顺序打包**发给大模型，人称、语气、前后文更连贯，推荐正式翻译时使用。

1. 准备一个 OpenAI 兼容接口或 Anthropic 的 API 密钥
2. 把密钥放进环境变量（默认读 `MLC_LLM_API_KEY`，也认 `OPENAI_API_KEY` / `ANTHROPIC_API_KEY`）
3. GUI：「LLM 设置」选预设 → 测试连接 → 保存；CLI：

```bash
set MLC_LLM_API_KEY=sk-xxxx     # Windows（PowerShell 用 $env:MLC_LLM_API_KEY="sk-xxxx"）
python -m mlc translate page.png -s ja -t zh --translator llm \
    --llm-base-url https://api.deepseek.com --llm-model deepseek-v4-flash
```

内置预设（品牌名与模型 ID 均保持官方写法，不应翻译）：

| 预设 | `base_url` | `model` |
|---|---|---|
| `DeepSeek` | `https://api.deepseek.com` | `deepseek-v4-flash` |
| `Qwen` | `https://dashscope.aliyuncs.com/compatible-mode/v1` | `qwen3.7-plus` |
| `Kimi` | `https://api.moonshot.cn/v1` | `kimi-k3` |
| `OpenAI` | `https://api.openai.com/v1` | `gpt-4o-mini` |
| `Anthropic Claude` | `https://api.anthropic.com` | `claude-opus-4-8` |

其他 OpenAI 兼容服务（本地 Ollama、oneapi 网关等）填对应 base_url / model 即可。

## 打包分享

双击 **`BuildPackage.bat`**（或 `python tools/make_package.py`）会在 `dist/` 生成
`MLC_v版本_日期.zip`——包含源码、启动脚本、示例、三语文档和 MIT 许可证。解压后双击
`StartMLC.bat` 即可使用（缺什么依赖会被引导安装）。

## 工作原理

| 阶段 | 模块 | 说明 |
|---|---|---|
| 检测 | `mlc/core/detect.py` | 经典图像处理：自适应二值化 → 按填充率过滤线条/边框/色块 → 膨胀连块 → 连通域取框；无需检测模型 |
| 识别 | `mlc/ocr/` | manga-ocr / PaddleOCR / Tesseract，统一接口按语言自动选择；大图自动降采样加速 |
| 翻译 | `mlc/translate/` | 免费链自动故障转移；LLM 整页上下文翻译；结果带缓存与去重 |
| 覆盖 | `mlc/core/inpaint.py` | 气泡纯色底整框垫色（水密不留残迹），气泡轮廓像素豁免；文字压画面时用修复算法（Telea）补出背景；深底亮字自动反转极性 |
| 植字 | `mlc/core/render.py` | 二分搜索最大适配字号；竖排从右往左、长音/括号旋转、句读点右上移位、行首禁则 |

配置保存在 `~/.mlc/config.json`（GUI 的选择会自动记住）。

## 常见问题

- **检测不到文字 / 误检**：优先换 PaddleOCR（`--ocr paddle`）或高精度档（`--ocr paddle-server`）；
  或在 `mlc/core/detect.py` 的 `DetectParams` 里调阈值。
- **Google 翻译连不上**：默认服务链会自动跳过它换 Bing/MyMemory，无需处理；挂代理则三个都可用。
- **PDF 输出变大**：页面被渲染成图片再合成。`--pdf-dpi` 调低可减小体积（默认 200）。
- **译文字体不好看**：`--font 路径.ttf` 或在配置里指定任意字体文件。
- **想校对译文**：加 `--save-json` 会输出每页的识别原文和译文 JSON。

## 已知限制（路线图）

- 检测采用经典图像处理，复杂背景上的艺术字/拟声词可能漏检 —— 计划接入深度学习检测模型
- 暂无"手动改译文后重新渲染"的编辑器（可先用 `--save-json` 校对）

## 许可证

本项目采用 [MIT License](LICENSE) 发布。Copyright (c) 2026 storyAura。

## 开发

```bash
pip install -e .[dev]
python -m pytest tests -q        # 单元测试（不联网、不加载模型）
python tools/make_sample.py      # 生成合成测试页（日文/中文/暗底三张）
python -m mlc translate sample/sample_ja.png -s ja -t zh   # 端到端验证
python tools/make_package.py     # 打包 zip 到 dist/
```
