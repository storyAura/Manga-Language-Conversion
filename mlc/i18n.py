"""界面多语言：极简 i18n。

用法：`from .i18n import t` 后 `t("add_images")` 取当前语言文案；
带占位符的用 `t("status_added", n=3, total=5)`。
缺某语言的词条自动回退中文；缺整个词条时原样返回 key（便于发现漏翻）。
"""
from __future__ import annotations

# 界面语言代码 -> 自称
UI_LANGS = {"zh": "中文", "en": "English", "ja": "日本語"}

_current = "zh"


def set_language(code: str) -> None:
    global _current
    _current = code if code in UI_LANGS else "zh"


def get_language() -> str:
    return _current


def t(key: str, **fmt) -> str:
    entry = TRANSLATIONS.get(key)
    if entry is None:
        return key
    text = entry.get(_current) or entry["zh"]
    return text.format(**fmt) if fmt else text


TRANSLATIONS: dict[str, dict[str, str]] = {
    # ---- 工具栏 ----
    "add_images": {"zh": "添加图片", "en": "Add Images", "ja": "画像を追加"},
    "add_folder": {"zh": "添加文件夹", "en": "Add Folder", "ja": "フォルダを追加"},
    "add_pdf": {"zh": "添加 PDF", "en": "Add PDF", "ja": "PDF を追加"},
    "clear": {"zh": "清空", "en": "Clear", "ja": "クリア"},
    "source_lang": {"zh": "源语言", "en": "Source", "ja": "原文"},
    "target_lang": {"zh": "→ 目标", "en": "→ Target", "ja": "→ 訳文"},
    "translator": {"zh": "翻译", "en": "Translator", "ja": "翻訳"},
    "llm_settings": {"zh": "LLM 设置", "en": "LLM Settings", "ja": "LLM 設定"},
    "direction": {"zh": "排版", "en": "Layout", "ja": "組み方向"},
    "inpaint": {"zh": "覆盖", "en": "Cover", "ja": "消去"},
    "out_format": {"zh": "输出", "en": "Output", "ja": "出力"},
    "show_boxes": {"zh": "预览显示检测框", "en": "Show detection boxes", "ja": "検出枠を表示"},
    "ui_language": {"zh": "界面语言", "en": "Language", "ja": "言語"},

    # ---- 主区域 ----
    "page_list": {"zh": "页面列表", "en": "Pages", "ja": "ページ一覧"},
    "original": {"zh": "原图", "en": "Original", "ja": "原文ページ"},
    "translated": {"zh": "译图", "en": "Translated", "ja": "翻訳ページ"},
    "canvas_hint": {
        "zh": "滚轮缩放 · 拖动平移 · 双击复位（两栏联动）",
        "en": "Wheel to zoom · Drag to pan · Double-click to reset (panes linked)",
        "ja": "ホイールで拡大 · ドラッグで移動 · ダブルクリックで戻す（両画面連動）",
    },
    "placeholder_src": {
        "zh": "添加图片 / PDF 后\n在左侧选择页面",
        "en": "Add images or PDFs, then\nselect a page on the left",
        "ja": "画像 / PDF を追加して\n左のリストからページを選択",
    },
    "placeholder_dst": {
        "zh": "点击「试译当前页」\n查看翻译效果",
        "en": "Click \"Translate This Page\"\nto preview the result",
        "ja": "「このページを試訳」を押すと\n結果をプレビュー",
    },
    "loading_page": {"zh": "正在加载页面…", "en": "Loading page…", "ja": "ページを読み込み中…"},

    # ---- 底部操作 ----
    "test_page": {"zh": "试译当前页", "en": "Translate This Page", "ja": "このページを試訳"},
    "batch_export": {"zh": "翻译全部并导出", "en": "Translate All & Export", "ja": "すべて翻訳して書き出し"},
    "stop": {"zh": "停止", "en": "Stop", "ja": "停止"},
    "open_export": {"zh": "打开导出目录", "en": "Open Export Folder", "ja": "書き出し先を開く"},
    "status_ready": {
        "zh": "就绪。添加图片或 PDF 开始。",
        "en": "Ready. Add images or a PDF to start.",
        "ja": "準備完了。画像か PDF を追加してください。",
    },

    # ---- 状态与提示 ----
    "status_added": {
        "zh": "已添加 {n} 页，共 {total} 页。",
        "en": "Added {n} page(s), {total} in total.",
        "ja": "{n} ページ追加（合計 {total} ページ）。",
    },
    "status_cleared": {"zh": "已清空列表。", "en": "List cleared.", "ja": "リストをクリアしました。"},
    "folder_empty": {
        "zh": "该文件夹里没有找到图片或 PDF。",
        "en": "No images or PDFs found in that folder.",
        "ja": "そのフォルダに画像 / PDF が見つかりません。",
    },
    "pdf_open_failed": {"zh": "打开 PDF 失败", "en": "Failed to open PDF", "ja": "PDF を開けません"},
    "title_test": {"zh": "试译", "en": "Translate", "ja": "試訳"},
    "msg_select_page": {
        "zh": "请先在左侧列表选择一页。",
        "en": "Select a page in the list first.",
        "ja": "左のリストからページを選択してください。",
    },
    "title_batch": {"zh": "批量翻译", "en": "Batch Translate", "ja": "一括翻訳"},
    "msg_add_first": {
        "zh": "请先添加图片或 PDF。",
        "en": "Add images or a PDF first.",
        "ja": "まず画像か PDF を追加してください。",
    },
    "status_test_done": {
        "zh": "试译完成：识别并翻译 {n} 处文本。",
        "en": "Done: recognized and translated {n} text region(s).",
        "ja": "完了：{n} 箇所のテキストを翻訳しました。",
    },
    "status_test_saved": {
        "zh": "试译完成：{n} 处文本，已导出 {name}",
        "en": "Done: {n} region(s), saved as {name}",
        "ja": "試訳完了：{n} 箇所、{name} に保存しました",
    },
    "remove_page": {"zh": "移除该页", "en": "Remove this page", "ja": "このページを削除"},
    "font_scale_label": {"zh": "字号", "en": "Font size", "ja": "文字サイズ"},
    "status_batch_done": {
        "zh": "批量完成：输出 {n} 个文件到 {dir}",
        "en": "Batch done: {n} file(s) exported to {dir}",
        "ja": "一括完了：{n} 個のファイルを {dir} へ書き出しました",
    },
    "exporting_to": {"zh": "导出到 {dir}", "en": "Exporting to {dir}", "ja": "{dir} へ書き出します"},
    "status_stopped": {"zh": "已停止。", "en": "Stopped.", "ja": "停止しました。"},
    "status_stopping": {
        "zh": "正在停止…（等待当前步骤完成）",
        "en": "Stopping… (finishing the current step)",
        "ja": "停止中…（現在の処理の完了を待っています）",
    },
    "error_title": {"zh": "MLC 出错了", "en": "MLC Error", "ja": "MLC エラー"},
    "status_error": {"zh": "出错：{msg}", "en": "Error: {msg}", "ja": "エラー：{msg}"},
    "cannot_start": {"zh": "无法开始", "en": "Cannot Start", "ja": "開始できません"},
    "load_failed": {
        "zh": "页面加载失败: {msg}",
        "en": "Failed to load page: {msg}",
        "ja": "ページの読み込みに失敗: {msg}",
    },
    "confirm_exit_title": {"zh": "退出", "en": "Quit", "ja": "終了"},
    "confirm_exit": {
        "zh": "翻译任务仍在进行，确定要退出吗？\n将在当前步骤完成后安全停止。",
        "en": "A job is still running. Quit anyway?\nIt will stop safely after the current step.",
        "ja": "翻訳ジョブが実行中です。終了しますか？\n現在のステップ完了後に安全に停止します。",
    },
    "status_safe_stop": {
        "zh": "正在安全停止，请稍候…",
        "en": "Stopping safely, please wait…",
        "ja": "安全に停止しています。お待ちください…",
    },
    "switch_lang_busy": {
        "zh": "任务进行中，请先停止再切换界面语言。",
        "en": "A job is running. Stop it before switching language.",
        "ja": "ジョブ実行中です。停止してから言語を切り替えてください。",
    },
    "llm_saved": {"zh": "LLM 设置已保存。", "en": "LLM settings saved.", "ja": "LLM 設定を保存しました。"},

    # ---- OCR 引擎安装 ----
    "install_missing_title": {"zh": "缺少 OCR 引擎", "en": "OCR Engine Missing", "ja": "OCR エンジン未導入"},
    "install_prompt": {
        "zh": "识别「{lang}」需要 OCR 引擎，当前尚未安装。\n\n"
              "是否现在自动安装 {engine}？\n下载量{size}，需要几分钟，期间请保持网络畅通。",
        "en": "Recognizing \"{lang}\" needs an OCR engine that is not installed.\n\n"
              "Install {engine} automatically now?\nDownload size {size}; it takes a few minutes.",
        "ja": "「{lang}」の認識に必要な OCR エンジンが未導入です。\n\n"
              "{engine} を今すぐ自動インストールしますか？\nダウンロード量{size}、数分かかります。",
    },
    "install_cancelled": {
        "zh": "已取消。也可手动运行：python -m mlc install {engine}",
        "en": "Cancelled. You can install manually: python -m mlc install {engine}",
        "ja": "キャンセルしました。手動でも可能: python -m mlc install {engine}",
    },
    "install_done": {"zh": "{engine} 安装完成。", "en": "{engine} installed.", "ja": "{engine} のインストール完了。"},
    "install_failed_title": {"zh": "安装失败", "en": "Install Failed", "ja": "インストール失敗"},
    "status_install_failed": {"zh": "安装失败。", "en": "Install failed.", "ja": "インストールに失敗しました。"},
    "installing_title": {"zh": "正在安装 {engine} …", "en": "Installing {engine}…", "ja": "{engine} をインストール中…"},
    "installing_note": {
        "zh": "正在下载并安装，请保持网络畅通，不要关闭本窗口……",
        "en": "Downloading and installing. Keep the network on and don't close this window…",
        "ja": "ダウンロード・インストール中です。このウィンドウを閉じないでください…",
    },
    "install_busy_title": {"zh": "安装进行中", "en": "Installing", "ja": "インストール中"},
    "install_busy": {
        "zh": "pip 正在下载安装，请等它完成。",
        "en": "pip is still working. Please wait for it to finish.",
        "ja": "pip 実行中です。完了までお待ちください。",
    },
    "install_cancel_btn": {"zh": "取消安装", "en": "Cancel install", "ja": "インストールを中止"},
    "install_cancelling": {
        "zh": "正在取消安装（终止 pip 并清理）…",
        "en": "Cancelling install (stopping pip)…",
        "ja": "インストールを中止しています（pip を停止中）…",
    },

    "warming": {
        "zh": "正在后台预加载 OCR 引擎（首次较慢，完成后试译无需等待）…",
        "en": "Preloading the OCR engine in the background…",
        "ja": "OCR エンジンをバックグラウンドで準備中…",
    },
    "warm_done": {"zh": "OCR 引擎已就绪。", "en": "OCR engine ready.", "ja": "OCR エンジン準備完了。"},

    # ---- 下拉框选项 ----
    "tr_free": {"zh": "免费 · 自动切换", "en": "Free · auto failover", "ja": "無料 · 自動切替"},
    "tr_bing": {"zh": "Bing 翻译", "en": "Bing", "ja": "Bing 翻訳"},
    "tr_google": {"zh": "Google 翻译", "en": "Google", "ja": "Google 翻訳"},
    "tr_mymemory": {"zh": "MyMemory", "en": "MyMemory", "ja": "MyMemory"},
    "tr_llm": {"zh": "LLM 大模型", "en": "LLM", "ja": "LLM（大規模モデル）"},
    "tr_echo": {"zh": "测试 (echo)", "en": "Test (echo)", "ja": "テスト (echo)"},
    "ocr_auto": {"zh": "自动选择", "en": "Auto", "ja": "自動選択"},
    "ocr_mangaocr": {
        "zh": "manga-ocr（日语最佳）",
        "en": "manga-ocr (best for JP)",
        "ja": "manga-ocr（日本語に最適）",
    },
    "ocr_paddle": {"zh": "PaddleOCR", "en": "PaddleOCR", "ja": "PaddleOCR"},
    "ocr_paddle_server": {
        "zh": "PaddleOCR 高精度（慢）",
        "en": "PaddleOCR HQ (slower)",
        "ja": "PaddleOCR 高精度（低速）",
    },
    "ocr_tesseract": {"zh": "Tesseract", "en": "Tesseract", "ja": "Tesseract"},
    "dir_auto": {"zh": "自动", "en": "Auto", "ja": "自動"},
    "dir_horizontal": {"zh": "横排", "en": "Horizontal", "ja": "横書き"},
    "dir_vertical": {"zh": "竖排", "en": "Vertical", "ja": "縦書き"},
    "inp_auto": {"zh": "自动", "en": "Auto", "ja": "自動"},
    "inp_fill": {"zh": "纯色填充", "en": "Solid fill", "ja": "塗りつぶし"},
    "inp_inpaint": {"zh": "修复填充", "en": "Inpaint", "ja": "修復塗り"},
    "fmt_keep": {"zh": "保持原格式", "en": "Keep format", "ja": "元の形式"},
    "fmt_png": {"zh": "PNG", "en": "PNG", "ja": "PNG"},
    "fmt_jpg": {"zh": "JPG", "en": "JPG", "ja": "JPG"},

    # ---- LLM 设置对话框 ----
    "llm_title": {"zh": "LLM 辅助翻译设置", "en": "LLM Translation Settings", "ja": "LLM 翻訳設定"},
    "llm_preset": {"zh": "预设服务:", "en": "Preset:", "ja": "プリセット:"},
    "llm_base_url": {"zh": "接口地址 base_url:", "en": "base_url:", "ja": "base_url:"},
    "llm_model": {"zh": "模型名 model:", "en": "model:", "ja": "model:"},
    "llm_style": {"zh": "接口风格:", "en": "API style:", "ja": "API 形式:"},
    "llm_key_env": {"zh": "密钥环境变量名:", "en": "API-key env var:", "ja": "キーの環境変数名:"},
    "llm_key": {"zh": "API 密钥:", "en": "API key:", "ja": "API キー:"},
    "llm_key_saved": {
        "zh": "API 密钥（已保存，留空不变）:",
        "en": "API key (saved; blank = keep):",
        "ja": "API キー（保存済・空欄で維持）:",
    },
    "llm_mode": {"zh": "内容类型:", "en": "Content type:", "ja": "コンテンツ種別:"},
    "llm_mode_manga": {"zh": "漫画对话", "en": "Manga dialogue", "ja": "漫画セリフ"},
    "llm_mode_illustration": {"zh": "插画 · 海报", "en": "Illustration / poster", "ja": "イラスト・ポスター"},
    "llm_mode_game": {"zh": "游戏截图", "en": "Game screenshot", "ja": "ゲーム画面"},
    "llm_mode_document": {"zh": "文档 · 说明", "en": "Document", "ja": "文書・説明"},
    "llm_note": {
        "zh": "密钥保存后不再回显。也可用环境变量 MLC_LLM_API_KEY（优先生效）。\n"
              "配置保存在 文档\\MLC\\config.json（密钥为明文，请留意本机安全）。",
        "en": "The key is never shown again after saving. Env var MLC_LLM_API_KEY\n"
              "takes priority. Config lives in Documents\\MLC\\config.json (plain text).",
        "ja": "キーは保存後に再表示されません。環境変数 MLC_LLM_API_KEY が優先。\n"
              "設定は ドキュメント\\MLC\\config.json に平文保存されます。",
    },
    "llm_test": {"zh": "测试连接", "en": "Test", "ja": "接続テスト"},
    "llm_testing": {"zh": "测试中...", "en": "Testing…", "ja": "テスト中…"},
    "llm_cancel": {"zh": "取消", "en": "Cancel", "ja": "キャンセル"},
    "llm_save": {"zh": "保存", "en": "Save", "ja": "保存"},
    "llm_ok": {
        "zh": "连接成功：hello -> {result}",
        "en": "Connected: hello -> {result}",
        "ja": "接続成功：hello -> {result}",
    },
    "llm_conn_failed": {"zh": "连接失败：{msg}", "en": "Connection failed: {msg}", "ja": "接続失敗：{msg}"},

    # ---- 流水线进度（GUI 状态栏 / CLI 都会显示）----
    "p_detect": {"zh": "检测文字区域", "en": "Detecting text regions", "ja": "テキスト領域を検出中"},
    "p_ocr_full": {
        "zh": "整页识别中（{engine}），大图需要一会儿…",
        "en": "Recognizing the page ({engine}); large pages take a while…",
        "ja": "ページ全体を認識中（{engine}）…",
    },
    "p_ocr_region": {
        "zh": "识别第 {i}/{n} 处文字",
        "en": "Recognizing text {i}/{n}",
        "ja": "テキスト認識中 {i}/{n}",
    },
    "p_translate": {
        "zh": "翻译 {n} 段文本（{name}）",
        "en": "Translating {n} text(s) via {name}",
        "ja": "{n} 件を翻訳中（{name}）",
    },
    "p_render": {
        "zh": "覆盖原文并植入译文",
        "en": "Covering originals and typesetting",
        "ja": "原文を消去して訳文を配置中",
    },
    "p_page": {"zh": "{name} 第 {i}/{n} 页", "en": "{name} page {i}/{n}", "ja": "{name} {i}/{n} ページ"},
    "p_done": {"zh": "完成", "en": "Done", "ja": "完了"},
}
