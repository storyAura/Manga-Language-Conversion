# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## 项目概述

MLC（Manga Language Conversion）：漫画多语言翻译工具。流水线为 **检测文字区域 → OCR 识别 → 翻译 → 覆盖原文 → 按目标语言排版植入译文**。支持日/中/英/韩互译，输入为图片、文件夹或 PDF，有 Tkinter GUI 和 CLI 两个入口。纯 Python，无构建步骤。

## 常用命令

```bash
python -m pytest tests -q                # 全部单元测试（<2 秒；不联网、不加载 OCR 模型，安全随时跑）
python -m pytest tests/test_render.py -q # 单个文件
python -m pytest tests -q -k overwrite   # 按名字筛选

python -m mlc doctor                     # 环境自检：依赖/OCR 引擎/翻译服务连通性/字体
python -m mlc                            # 启动 GUI（无参数默认进 GUI）
python -m mlc translate <输入> -s ja -t zh   # CLI 翻译（文件/文件夹/PDF）
python tools/make_package.py             # 打包分发 zip 到 dist/（BuildPackage.bat 是它的 GBK 启动器）
```

端到端回归验证（改动 detect/render/inpaint 后必跑）：

```bash
python tools/make_sample.py              # 生成合成测试页 sample/sample_ja.png（含陷阱元素）
python -m mlc translate sample/sample_ja.png -s ja -t zh --translator echo   # 离线跑通全流程
# 合成页上有速度线、实心色块、带边框旁白框三个"陷阱"，正确结果是恰好检出 3 个文字区域。
# 用 --translator free 可测真实翻译（本机 Bing/Google/MyMemory 均可直连）。
```

本机环境：manga-ocr 与 PaddleOCR 均已安装、模型已缓存（日/中/英/韩全语言开箱即用）；Tesseract 未安装。中文/PaddleOCR 路径回归：`tools/make_sample.py` 也会生成 `sample/sample_zh.png`，用 `python -m mlc translate sample/sample_zh.png -s zh -t en --ocr paddle --translator echo` 验证（判据：恰好 3 处文本、气泡与旁白框轮廓完好、无原文残迹）。

PaddleOCR 兼容性（paddle_engine.py）：3.x 初始化必须 `enable_mkldnn=False`（绕开 paddlepaddle 3.x Windows CPU 的 PIR/oneDNN 崩溃 `ConvertPirAttribute2RuntimeAttribute`）；`parse_paddle_result` 同时解析 3.x 字典式（rec_texts/rec_polys）和 2.x 元组式两代返回结构。管线缓存是**模块级** `_PIPELINES`（跨引擎实例共享，防止切换语言反复重建）；初始化经 `_quiet_init` 静默——注意是 `_silence_output()` 的 **os.dup2 文件描述符级重定向**：paddle 会开子进程跑 `where nvcc` 探测 CUDA（CPU 机器上每次打一行"信息: 用提供的模式无法找到文件。"），子进程继承真实控制台句柄，Python 层 redirect_stdout 拦不住；`use_doc_*` / `use_textline_orientation` 关闭（漫画不需要文档矫正，省 3 个模型）。`paddle-server`（GUI"高精度"）= PP-OCRv5_server 检测/识别模型，初始化失败自动回退默认档。超过 `_MAX_OCR_PIXELS`（350 万像素）的大图先降采样再识别、坐标经 `rescale_regions` 放回原图（长条漫画提速的关键；已用 900×6000 长图实测五段全部命中）。深底亮字回归用 `sample/sample_dark.png`（en→zh，判据：文字涂回黑底、绿框和亮色条完好）。

## 架构

### 流水线与两类 OCR 引擎（core/pipeline.py 是总调度）

`Pipeline.process_image()` 按 `OcrEngine.detects` 标志走两条路径：

- `detects=False`（manga-ocr、tesseract）：先用 `core/detect.py` 的经典 CV 检测找出文字框，再逐框裁剪送引擎"认字"。
- `detects=True`（paddle）：引擎整页自带定位，跳过 detect.py，但其逐行输出要经 `detect.merge_text_lines()` 合并成气泡级区块。

翻译方向决策在 `pipeline._apply_direction()`：auto 规则为 目标日语→全竖排、目标中文→跟随原文方向、英/韩→横排。

### 注册表模式（新增引擎/翻译服务只改一处）

- OCR：`mlc/ocr/__init__.py` — `ENGINE_PRIORITY` 定义 auto 模式下各语言的引擎优先级；`engine_available()` 用 `importlib.util.find_spec` 判断安装与否（**不能真 import**，会连带加载 PyTorch）。模型加载全部延迟到首次 recognize。引擎缺失时 `resolve_engine` 抛 `OcrEngineMissing`（带 `candidates` 可自动安装列表）——GUI 捕获它弹一键安装（`mlc/installer.py` 调 pip 流式输出，装完 `importlib.invalidate_caches()` 让 find_spec 立刻生效），CLI 对应 `python -m mlc install <engine>`。tesseract 因需系统程序不在自动安装之列。
- 翻译：`mlc/translate/__init__.py` 的 `create_translator()`。子类只实现 `_translate_batch()`；基类 `translate()` 统一做缓存、**批内重复文本去重**、等长校验（`len(out)==len(in)` 是硬契约，违反直接抛错）。

### 语言代码单点管理（mlc/langs.py）

内部统一用 `ja/zh/en/ko`，入口处经 `normalize_lang()` 归一化。各服务的代码映射表（Google 的 `zh-CN`、Bing 的 `zh-Hans`、Paddle 的 `japan` 等）**只允许存在于 langs.py**，引擎内部按表换算。

### 不可变数据约定

`core/types.py` 全部是 `frozen=True` dataclass。区域经过各阶段（识别→翻译→定方向）用 `.with_()` 生成新对象；图像处理函数（`cover_regions`、`render_page`）返回新图、绝不改传入的图。配置同理：`AppConfig` frozen，更新用 `dataclasses.replace`。

### 覆盖机制（core/inpaint.py）——水密垫色 + 容器豁免

`cover_regions` 的最终形态（每一条都是实测踩坑后定下的，动之前先跑三张回归样张）：

1. **纯色底走"整框垫色"**：检测框（padded）整块涂成周边背景色——水密，不依赖阈值抠字，抗锯齿灰字/JPEG 噪声不可能留残迹（残迹会和新字"糊成一坨"，实测教训）。**豁免容器像素**：穿过框角的气泡轮廓（`CONTAINER_RATIO`：成分两维都 ≥ 文字框 1.2 倍）不被涂掉。复杂背景（周边 std 高）才走 Telea 修复，掩码只含笔画。
2. **极性判定 `_pick_polarity`**："背景包围文字"——窗口内局部大津分割后看**窗口边框**哪侧占多数即背景侧；padded 层级五五开（边框压在字上）就升级到更大窗口再判。不要改回"取样环中位亮度"——环压在密集汉字上会误判（实测把白底黑字判成深底亮字，白色背景被当容器豁免，整段不覆盖）。
3. **墨迹掩码 `_ink_mask`** = 自适应阈值（抓抗锯齿灰边）∪ 全局阈值（补粗笔画实心内部）。注意亮侧全局阈值在浅色页上会把整个背景标成"墨"——所以掩码只在极性选定后使用，不能反过来用掩码判极性（踩过的循环依赖坑）。
4. **迭代收集**：汉字顶部不连通的小笔画（彳、亠…）在紧框外——用已收集笔画外接框作新种子再扫，≤3 轮。
5. **背景色取样**：padded 环 + `exclude=ink` 剔除墨迹像素；不能挪到 cap 外缘（会跑出气泡采到页面底色，实测把白气泡垫成深蓝）。
6. **垫色按背景连通域裁剪**：矩形只涂"与文字同属一个背景连通域（取 tight 框内占比最高者）"的像素——检测框角戳出气泡时，外面的画面属于别的连通域不会被误涂（实测白角 bug）。气泡带开口尾巴导致内外连通时自动退化为整框垫色，不会更糟。

**行合并防串泡**（detect.merge_text_lines）：按轴向判定（竖直堆叠要求 x 投影重叠≥40% 且行距≤0.8 行高；水平接续要求 y 重叠≥60%、间距≤1.0 单位），并做**轮廓阻隔检测**。阻隔用**连通性判定**而非找直线：走廊内非墨像素做连通域，两个边缘不再连通 = 被任意形状的分界线（直线/斜线/**弧线**）切断 → 不同气泡。逐行密度找直线的老方法探不到斜穿的弧（复合气泡的分界弧每行只占几像素，实测漏判）。掩码"整片是墨"（≥50%）= 极性不适用直接忽略（深色页白气泡内部在亮色掩码里全是"墨"，实测曾致同泡行全部拒合）。paddle 传入 `_stroke_masks(image)` 深/亮两极性掩码。间距阈值与阻隔是**成对调的**：阻隔可靠才能放宽间距，反之必须收紧——复合气泡（两泡交融、之间无任何边框线）只能靠几何间距分离。**最后一道保险是行距节奏切分 `_split_by_pitch`**：OCR 框自带余量（框比字高）会吃掉框间隙、让几何规则在真实页面上误合——节拍（行顶到行顶）不受余量影响，段落内节拍稳定、跨泡处突跳（>1.6×基准且>1.2 字高）就切开；≥3 行才启用。回归样张两张：`sample_adjacent.png`（深色页+双白气泡：泡内合并+泡间分离+无白角）、`sample_compound.png`（复合气泡：两组文字仅靠间距/节奏分离）。

### GUI 引擎预热

卡 UI 的不是模型加载而是 **Paddle 推理**（2026-07 心跳探针实测）：两家引擎的模型加载（各约 10s）在后台线程都不饿主线程（可感知停顿 0 次）；manga-ocr/PyTorch 推理会周期性放 GIL（0.39s/框、零冻结）；**PaddleOCR 的 C++ 推理全程持有 GIL**——整页约 5.5s 推理让 Tk 主循环冻结约 5.4s（分约 5s 检测 + 约 0.6s 识别两段），批量任务每页冻一次，窗口"未响应"。`_warm_engine_async` 在启动 1.5s 后和切换源语言/OCR 引擎时后台预加载并跑一张 48×48 小图触发真实模型加载（其推理只冻约 0.1s），点「试译」时省去加载等待；缺引擎时静默跳过（交给一键安装流程）。**消除 Paddle 推理冻结的唯一途径是把推理挪进子进程**（roadmap）。改 GIL 相关结论前先用心跳探针复测：主线程 `sleep(0.01)` 循环记录两次醒来的间隔、后台线程跑目标操作，间隔 >100ms 即一次可感知冻结。

无 OpenCV 时退化为 `expand_to_clean_edges` 矩形方案。回归三件套：`sample_zh.png`（zh→ja，紧框+宽扁框横排）、`sample_dark.png`（en→zh，反色）、`sample_ja.png`（ja→zh）。渲染方向：目标日语时宽扁框（h < w×0.75）自动改横排，否则竖排退化成"一列一字"像倒写。

### 检测调参方法论（core/detect.py）

检测是经典图像处理，无深度模型。误检过滤靠"文字指纹"三道关卡，阈值都有讲究：

1. 第一遍连通域按 **bbox 填充率** 过滤：`<0.05` 且较长 = 线条美术；大而 `<0.10` = 气泡/边框轮廓；`>0.65` 且大 = 实心涂黑。
2. 膨胀连块后按面积/密度过滤（参数在 `DetectParams`）。
3. 合框后用**原图暗像素占比 ≤0.55** 兜底拦实心块（自适应二值化对大实心块只留边缘环，第 1 关拦不住）。

改这些阈值必须用合成测试页回归（见上），`tests/test_detect.py` 也锁定了各陷阱场景。已知限制：白字黑底（反色）文字会被第 3 关误杀，属有意取舍。

### 排版渲染（core/render.py）

**字体按文本内容回退**（`font_for_text`）：字体缺字形会渲染成豆腐块——英文字体不含 CJK，译文里混有汉字/假名（人名、echo 测试器、翻译服务漏翻）时按检测到的文字系统回退到 zh/ja 字体；谚文任何情况下都回退韩文字体（中日字体不含谚文）。

**换行是软分隔**（`merge_soft_breaks`）：译文里的 \n 是 OCR 合行的痕迹（翻译服务原样带回），排版前合并成整段重新折行——否则几行短句各占一行、字号被行数卡到很小（用户实际反馈过）。CJK 接缝直连、拉丁接缝补空格。

**行首禁则与二分搜索的相互作用**（踩坑记录）：禁则标点悬挂若不检查宽度，会让"某字号恰好行尾轮到标点"的行超宽 → `fits(size)` 变**非单调** → 二分搜索坍缩到极小字号（实测 15 号）。现行方案：标点放不下时**整字下移**（前一字连同标点移到下行），仅前一字符也是标点时才悬挂；宽度判定容忍恰好一个尾随禁则标点（`_fit_width`）。改 wrap 逻辑时务必想清楚对 fits 单调性的影响。字号用二分搜索找"能塞进框的最大值"。竖排有三条日文排版惯例：长音/括号类字符和 ASCII 逐字**旋转 90°**（`_paste_rotated` 贴透明小图）、句读点移到格子右上角、**所有列顶部对齐**（不是各列独立居中）。横排换行遵守行首禁则（`_NO_LINE_START` 标点宁可超宽也不落行首）。

### 界面多语言（mlc/i18n.py）

GUI 与流水线进度的**所有**用户可见文案都必须经 `i18n.t("key")` 取词——新增界面文字时在 `TRANSLATIONS` 加词条并**补齐 zh/en/ja 三语**（`tests/test_i18n.py` 有完整性测试，缺一语就红）。带参数用 `t(key, n=…)` 的 format 占位。当前语言存在 `AppConfig.ui_lang`；GUI 切换语言走 `_rebuild_ui()`：销毁全部控件重建 `_build_ui()`，页面列表/翻译结果等状态都在控件之外所以天然保留。任务运行中禁止切换（worker 引用着旧控件消息）。README 三语版本：README.md（中）/ README.en.md / README.ja.md，改功能记得三份同步。

### 批量导出默认目录

GUI「翻译全部并导出」不弹目录选择，直接写 `config.default_export_dir()` = `app_root()/导出/YYYY-MM-DD/`，完成后自动 `os.startfile` 打开。`app_root()` 优先取源码目录（`mlc/` 的上级、可写），否则退回 cwd。同日多次导出落同一文件夹、同名覆盖是有意行为（重跑=更新）。

### GUI 预览画布（gui/widgets.py）

`ImageCanvas` 支持滚轮缩放/拖动/双击复位，原图|译图两栏经 `link()` 互相联动。性能核心是**视口渲染**：`compute_viewport()`（纯函数，有单测）算出可见区域，先 `crop` 再 `resize`——重绘开销只和窗口大小成正比，与页面大小无关（长条漫画也流畅）。`<Configure>` 事件做了 50ms 去抖。页面原图的读盘在后台线程（`_load_in_background` + "orig" 队列事件），选中大图不会冻住主线程。同一页刷新（如译图就绪、切换检测框）**保持缩放位置**（`reset_view=item != _shown_item`）——这是刻意的对照体验，别改掉。

### GUI 线程模型（gui/app.py）

工作线程 + `queue.Queue` + 主线程 `after()` 轮询。三条硬规则：

1. **Tk 控件只在主线程碰**：`Pipeline` 必须在主线程经 `_make_pipeline_safe()` 构建（要读下拉框），再作为参数传给 worker。
2. `_orig_cache` 被双线程访问，读写必须持 `_cache_lock`（慢 IO 放锁外）。
3. 取消机制：`cancel_event` 在 `pipeline._tick()` 检查点抛 `MlcCancelled`，检查点永远在 `pageio.save_*` 之前，所以正常取消不会留下半截文件；`_on_close` 靠等待 worker 退出（而非直接 destroy）维持这一保证。

### 数据安全护栏（不要移除）

`Pipeline.process_file()` 开头有"输出路径==输入路径时自动改名"的护栏，防止批量翻译覆盖用户的原始扫图；GUI `_work_batch` 另有跨文件夹同名去重。`tests/test_pipeline.py` 中两个 `*never_overwrites` 测试锁定此行为。

### LLM 翻译（translate/llm.py）

刻意保持供应商中立（裸 HTTP，不依赖任何 SDK），双风格：OpenAI 兼容 和 Anthropic Messages。注意 **Anthropic 分支不能传 `temperature`**（新版 Claude 模型会 400）。协议是整页文本打包成 JSON 数组、要求等长返回；`_extract_json_array()` 用括号配对扫描容忍代码块和废话，长度不符自动退回逐条翻译。

## 测试设计

单元测试全部纯逻辑：OCR 用 `FakeOcr`、翻译用 `EchoTranslator` 注入（见 `tests/test_pipeline.py`），带文字的合成图由 `conftest.draw_text_page()` 用系统真字体绘制（`zh_font` fixture 找不到字体时自动 skip）。需要联网或模型的验证一律走上面的端到端命令，不进 pytest。

## Windows 注意事项

- 控制台默认 GBK：CLI 入口已 `sys.stdout.reconfigure(encoding="utf-8")`，新增打印日/韩文的入口要照做。
- **`StartMLC.bat` 必须保持 ANSI(GBK) 编码 + CRLF 换行**。cmd 对 LF-only 批处理的解析会行帧错位、把行的碎片当命令执行（UTF-8 中文更会在 chcp 生效前吞掉行尾）。Write/Edit 工具输出 UTF-8+LF，**不能直接用它们改这个文件**——需通过 PowerShell 写入：`[IO.File]::WriteAllText(path, $content.Replace("`n","`r`n"), [Text.Encoding]::GetEncoding(936))`。
- 字体目录用 `%SystemRoot%\Fonts`（不能硬编码 `C:\Windows`）；各语言候选字体表在 `mlc/fonts.py` 的 `CANDIDATES`。
- 配置文件在 `~/.mlc/config.json`；LLM 密钥优先从环境变量读（默认 `MLC_LLM_API_KEY`）。
