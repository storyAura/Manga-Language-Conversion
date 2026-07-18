# Manga Language Conversion (MLC)

[中文](README.md) | [English](README.en.md) | **日本語**

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

漫画の多言語翻訳ツール：ページ上のテキストを自動検出・認識し、翻訳したうえで
原文を消去、ターゲット言語の組版習慣に合わせて訳文をその場に植字します。

```
原稿 ──▶ テキスト検出 ──▶ OCR ──▶ 翻訳 ──▶ 原文消去 ──▶ 植字 ──▶ 完成
```

## GUI プレビュー

<p align="center">
  <img src="sample/readme/mlc_gui_zh_to_en.png" alt="MLC で中国語漫画を英語へ翻訳した実行画面" width="100%">
</p>
<p align="center"><sub>実際の漫画を中国語 → 英語へ翻訳：原文と訳文を連動表示</sub></p>

| 中国語 → 日本語 | 中国語 → 韓国語 |
|:---:|:---:|
| ![中国語漫画を日本語へ翻訳](sample/readme/mlc_gui_zh_to_ja.png) | ![中国語漫画を韓国語へ翻訳](sample/readme/mlc_gui_zh_to_ko.png) |
| **英語 → 中国語（暗い背景）** | **テキスト領域の検出枠** |
| ![暗い背景の英語を中国語へ翻訳](sample/readme/mlc_gui_en_to_zh.png) | ![中国語から韓国語への翻訳と検出枠の表示](sample/readme/mlc_gui_zh_to_ko_detection.png) |

## 特長

- **対応言語**：日本語 / 簡体字中国語 / 英語 / 韓国語 の相互翻訳。**UI 言語も切替可能**（中文 / English / 日本語、既定は中国語）
- **組版を理解**：縦書き日本語を自動判定。訳文はターゲット言語の習慣で組む（日本語訳は縦書き――横長のフキダシは自動で横書きに、中国語は原文の方向に追従、英/韓は横書き）。フォントサイズはフキダシに合わせて自動調整
- **入力**：画像 1 枚（png/jpg/webp/bmp）、フォルダ丸ごと（階層を保持）、PDF（ページごとに翻訳して PDF に再構成）
- **GUI**：原文｜訳文の 2 画面プレビュー（**ホイール拡大 / ドラッグ移動 / ダブルクリックで戻す、両画面連動**）、検出枠の表示、1 ページ試訳、一括書き出し。縦長ページも可視領域のみ描画するので軽快
- **一括書き出し**：既定で `アプリのフォルダ/导出/日付/` に出力し、完了後にフォルダを自動で開く
- **CLI** でのバッチ処理にも対応
- **翻訳サービス**：既定は無料（Bing → Google → MyMemory を自動切替、キー不要）。LLM（DeepSeek / Qwen / Kimi / OpenAI / Claude など）を接続すればページ全体を文脈ごと翻訳、人称や口調が安定
- **OCR エンジン差し替え可**：manga-ocr（日本語漫画に最適）/ PaddleOCR（中英韓日対応、**高精度モード**あり）/ Tesseract（フォールバック）。未導入なら GUI から**ワンクリック自動インストール**
- **暗背景の明色文字にも対応**：黒地に白/緑の文字（端末風・夜景ページ）は極性を自動判定し、暗い下地に塗り戻す

## インストール

Python 3.9+ が必要です（Windows は [python.org](https://www.python.org/downloads/) のインストーラ推奨。tkinter 同梱）。

```bash
# 1. コア依存
pip install -r requirements.txt

# 2. OCR エンジン（最低 1 つ。GUI 起動なら未導入時に自動インストール案内が出るので省略可）
python -m mlc install mangaocr   # 日本語漫画に最適（PyTorch 依存、約 2GB）
python -m mlc install paddle     # 中/英/韓/日 汎用（約 700MB）

# 3.（任意）CLI ツールとして登録
pip install -e .
```

セルフチェックで依存・OCR・翻訳サービス・フォントを確認：

```bash
python -m mlc doctor
```

> **manga-ocr のモデル**：初回に HuggingFace から約 450MB をダウンロードします。
> 失敗した場合は自動でミラーに切り替えます（手動なら環境変数
> `HF_ENDPOINT=https://hf-mirror.com` を設定）。

## クイックスタート

### GUI（まずはこちらで）

```bash
python -m mlc          # または python -m mlc gui
```

Windows ではプロジェクト直下の **`StartMLC.bat` をダブルクリック**でも起動できます
（引数はそのまま渡ります。例：`StartMLC.bat doctor`）。

1. 「画像を追加 / フォルダを追加 / PDF を追加」でページを読み込む
2. 原文・訳文の言語を選ぶ（必要な OCR エンジンが未導入なら**ワンクリック自動インストール**のダイアログが出ます）
3. 左のリストでページを選び **「このページを試訳」** ―― 2 画面で見比べ。赤枠が検出領域、ホイール拡大で一字ずつ確認可能
4. 良ければ **「すべて翻訳して書き出し」** ―― `アプリのフォルダ/导出/今日の日付/` に出力され、フォルダが自動で開きます
5. UI 言語は右上で切替（中文 / English / 日本語）。即時反映され、次回も記憶されます

### CLI

```bash
# 画像 1 枚：同じフォルダに page01.zh.png を出力
python -m mlc translate page01.png -s ja -t zh

# フォルダ丸ごと（再帰、階層保持）：<フォルダ>_MLC_zh/ に出力
python -m mlc translate ./manga -s ja -t zh

# PDF：ページごとに翻訳して PDF に再構成
python -m mlc translate volume1.pdf -s ja -t zh

# 主なオプション
python -m mlc translate ./dir -s ja -t en \
    -o ./out \
    --translator llm \          # LLM で翻訳
    --ocr paddle-server \       # 高精度 OCR
    --direction horizontal \    # 横書きを強制
    --save-json                 # 認識/翻訳結果を JSON でも出力（校正用）

python -m mlc translate --help
python -m mlc langs
```

## LLM 翻訳

無料サービスは 1 文ずつの翻訳ですが、LLM は**ページ内のフキダシを読み順にまとめて**
渡すため、人称・口調・文脈が通ります。本番の翻訳にはこちらを推奨。

1. OpenAI 互換エンドポイントまたは Anthropic の API キーを用意
2. キーは環境変数へ（既定は `MLC_LLM_API_KEY`。`OPENAI_API_KEY` / `ANTHROPIC_API_KEY` も可）
3. GUI：「LLM 設定」→ プリセット選択 → 接続テスト → 保存。CLI：

```bash
set MLC_LLM_API_KEY=sk-xxxx     # Windows（PowerShell は $env:MLC_LLM_API_KEY="sk-xxxx"）
python -m mlc translate page.png -s ja -t zh --translator llm \
    --llm-base-url https://api.deepseek.com --llm-model deepseek-v4-flash
```

内蔵プリセット（ブランド名とモデル ID は公式表記のため翻訳しません）：

| プリセット | `base_url` | `model` |
|---|---|---|
| `DeepSeek` | `https://api.deepseek.com` | `deepseek-v4-flash` |
| `Qwen` | `https://dashscope.aliyuncs.com/compatible-mode/v1` | `qwen3.7-plus` |
| `Kimi` | `https://api.moonshot.cn/v1` | `kimi-k3` |
| `OpenAI` | `https://api.openai.com/v1` | `gpt-4o-mini` |
| `Anthropic Claude` | `https://api.anthropic.com` | `claude-opus-4-8` |

その他の OpenAI 互換サービス（ローカル Ollama など）も base_url / model を
入れるだけで使えます。

## 配布用パッケージ

**`BuildPackage.bat`** をダブルクリック（または `python tools/make_package.py`）すると
`dist/MLC_v<版本>_<日付>.zip` が生成されます。ソース・起動スクリプト・サンプル・
3 言語の README・MIT ライセンスを同梱。解凍後は `StartMLC.bat` を実行するだけです
（足りない依存は案内に従ってインストール）。

## 仕組み

| 工程 | モジュール | 説明 |
|---|---|---|
| 検出 | `mlc/core/detect.py` | 古典的画像処理：適応二値化 → 塗り率で線/枠/ベタを除外 → 膨張 → 連結成分。検出モデル不要 |
| 認識 | `mlc/ocr/` | manga-ocr / PaddleOCR / Tesseract を共通インターフェースで言語別に自動選択。巨大ページは自動縮小して高速化 |
| 翻訳 | `mlc/translate/` | 無料サービスのフェイルオーバー連鎖。LLM はページ単位の文脈翻訳。キャッシュ＋重複排除 |
| 消去 | `mlc/core/inpaint.py` | 単色下地のフキダシは検出枠全体を周囲色で塗り潰し（水密＝消し残りゼロ）、フキダシの輪郭画素は除外して保護。絵の上の文字は Telea 修復。暗地の明色文字は極性を自動反転 |
| 植字 | `mlc/core/render.py` | 二分探索で収まる最大フォントサイズを決定。縦書きは右→左の段組、長音・括弧の回転、句読点の右上寄せ、行頭禁則 |

設定は `~/.mlc/config.json` に保存されます（GUI の選択は自動記憶）。

## FAQ

- **検出漏れ / 誤検出**：PaddleOCR（`--ocr paddle`）か高精度モード（`--ocr paddle-server`）を試す。しきい値は `mlc/core/detect.py` の `DetectParams`
- **Google 翻訳に繋がらない**：既定チェーンが自動で Bing/MyMemory に切り替えるので対応不要
- **PDF が大きくなる**：ページを画像として再構成するため。`--pdf-dpi` を下げると軽くなる（既定 200）
- **フォントを変えたい**：`--font パス.ttf` か設定ファイルで指定
- **訳文を校正したい**：`--save-json` で各ページの原文・訳文を JSON 出力

## 既知の制限（ロードマップ）

- 検出は古典的手法のため、複雑な背景上のデザイン文字・擬音は取りこぼすことがある（DL 検出器を導入予定）
- 「訳文を手で直して再植字」するエディタは未実装（当面は `--save-json` で校正）

## ライセンス

[MIT License](LICENSE) のもとで公開しています。Copyright (c) 2026 storyAura。

## 開発

```bash
pip install -e .[dev]
python -m pytest tests -q        # ユニットテスト（ネット・モデル不要）
python tools/make_sample.py      # 合成テストページ生成（日/中/暗背景）
python -m mlc translate sample/sample_ja.png -s ja -t zh   # E2E 確認
python tools/make_package.py     # dist/ に配布用 zip を生成
```
