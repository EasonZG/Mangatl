# Mangatl 开发日志

## 2026-12-05

- 确认需求：本机桌面应用、输入为图片目录、日译中、DeepSeek 在线翻译、悬停显示译文。
- 选定技术方案：PySide6 单体桌面应用；comic-text-detector 做文本检测，manga-ocr 做行级 OCR，DeepSeek JSON 模式整页翻译；结果存 `漫画目录/.mangatl/pages/*.json`。
- 环境检查：Python 3.13.5；PyPI 可用；HF 镜像可用；GitHub 直连超时，经本地代理 7890 可下载；DeepSeek API 与 key 验证通过，JSON mode 正常。
- 下载并解压 comic-text-detector master 源码（vendor/），下载 comictextdetector.pt（约 80 MB）。
- 下载 mokuro 源码作为 OCR 预处理参考：text_height=64，竖排行在送入 manga-ocr 前旋转回竖排，长行按文字掩码密度切块。
- 依赖安装完成：PySide6 6.12.1、torch 2.15.0 CPU、transformers 4.57.6、manga-ocr 0.1.16 等。
- manga-ocr 模型手动从 hf-mirror 下载到 `models/manga-ocr-base`；在真实页面裁剪上验证 OCR 正常，例如“前略おふくろ様晴れてあたしは高校に入学できました”识别正确。
- DeepSeek 翻译验证通过：整页多块翻译、JSON 模式、上下文、中文标点提示均正常。
- PySide6 界面完成并通过冒烟测试：打开文件夹、缩略图、按宽适配、缩放平移、悬停译文、双击编辑、处理任务线程、停止、设置。
- 用人工标注的测试数据 `devdata/vol1` 验证了覆盖层和 tooltip 渲染；原生 Windows 平台字体正常。
- 发现并修复：加载文件夹后处理动作未启用；工具提示字体；默认适配宽度；框线可见性；pkg_resources 在 setuptools 84 中移除，改用 packaging；开发模式不再创建 AppData 用户目录。
- 用假检测器跑通完整管线（OCR → DeepSeek → 存储）和 PySide6 后台任务线程，验证进度、页面刷新、缩略图状态均正常。
- 翻译提示词迭代到 v3，要求使用中文标点，输出质量明显改善。
- 用户报告“处理全部”报错 `module numpy has no attribute bool8`。原因是 NumPy 2 移除了 `np.bool8`、`np.float_`、`np.int0`，vendor 代码仍在用。已修：
  - `utils/io_utils.py`：`NP_BOOL_TYPES`、`NP_FLOAT_TYPES` 去掉已移除别名；
  - `utils/imgproc_utils.py`：`np.int0` 改为 `np.int64`。
- 用户授权后，真实检测器跑通：第 1 页 9 块，第 2 页 10 块，第 3 页 7 块，第 4 页通过 UI 后台任务处理 13 块，OCR 与译文质量正常。
- 已处理到第 15 页（14 页完整翻译，15 页 OCR 完成、译文待补），全量处理因 CPU 约 30-40 秒/页而暂停；再次点“处理全部”会跳过已完成页面并继续。
- 真实页面调试图确认框线与气泡对齐；DeepSeek 能结合上下文纠正部分 OCR 错误，例如把误识的“元男子校”结合语境译回“原男子高中”。
- 用真实侧车数据重启应用验证：第 1 页显示“· 译”，第 15 页显示“· OCR”，状态栏显示 9 个文本块全部已翻译，悬停 tooltip 内容正确。
- 调试产物已重新生成到测试漫画目录 `.mangatl/debug`：前 15 页框线预览和 535 行 report.txt。

### 第二轮改进（2026-12-05 下午）

- 用户提出四项：CUDA、编辑框（删除/改范围/移动）、悬停只显示译文且放在框下方、翻页保留缩放和位置。
- 安装 CUDA 版 torch：下载 `torch-2.9.1+cu128-cp313-cp313-win_amd64.whl`（2.86 GB）和 `torchvision-0.24.1+cu128`，SHA256 校验通过后用 uv 覆盖安装。`torch.cuda.is_available()` 为 True，RTX 4050 可用。
- Pipeline/CLI/Worker 改为自动选择设备；`MANGATL_DEVICE=cpu` 可强制 CPU。日志显示加载模型（cuda）。
- 实测 CUDA：4 页 21 秒（含模型加载、翻译和调试图），单页约 4-6 秒。
- tooltip 改为只显示译文，默认位于文本框下方，空间不足时翻到上方。
- 翻页保留缩放和归一化视口中心；自动测试结果为 scale 1.3 → 1.3，中心 (0.5, 0.502) → (0.5, 0.502)。
- 新增“编辑框”模式：蓝色框、四角手柄，拖动移动/缩放，改动写回 JSON；Delete 删除，Ctrl+Z 撤销；编辑对话框新增“删除此框”。
- 自动测试：移动后 bbox 从 [1013,63,1124,390] 变为 [1025,78,1136,405] 并写入 JSON；删除后 9→8 块，撤销后恢复 9 块。
- 用 CUDA 处理测试卷剩余页面：53 页约 6 分钟，含每页 DeepSeek 翻译和最后 67 张调试图生成；无错误。
- 全量结果：67 页 JSON，66 页有文本且全部翻译，第 25 页无文字；52 页由 CUDA 处理。
- 最终 UI 验证：缩略图 66 个“译”+1 个“无字”，第 67 页 11 块全译，tooltip 只显示译文且位于框下方。

### 第三轮改进（2026-12-05 傍晚）

- 用户反馈：翻译框文字太大、四周留白太多、位置不理想，希望接近 r34/danbooru 的译文便签样式；同时要求启动时不再弹出控制台窗口。
- 将 `app/tooltip.py` 从屏幕 QWidget 提示改为页面场景中的 `TranslationNoteItem`（QGraphicsItem）：
  - 白底、1px 细黑框、无圆角、紧凑内边距、正常字重。
  - 字号为页面宽度的 1.8%（1280 宽页面为 23px），最大宽度为页面宽度的 22%，随缩放和平移。
  - 优先放在文本框下方；左右两种对齐中选择与其他文本框重叠更少的一侧；下方被其他文本框占用或超出页面时才放到上方。
- `PageView` 负责显示和隐藏便签，移除 `main_window` 中的 `TranslationTooltip` 及屏幕坐标逻辑。
- `run.bat` 改用 `start "" pythonw.exe main.py`，批处理立即退出；新增 `Mangatl.lnk`，目标是 `pythonw.exe` + `main.py`，双击无控制台。
- 验证：
  - 第 1、2、5、67 页预览截图，便签宽度 123 到 282px，位置在文本框下方或必要的上方，视觉接近参考图。
  - 行为测试全部通过：加载隐藏、悬停显示、离开隐藏、点击固定、固定刷新、再次点击取消、翻页隐藏、编辑模式隐藏、不覆盖当前文本框。
  - `compileall` 通过；`run.bat` 实测 0.111 秒返回并启动 `pythonw`。
- 用户当前仍开着 17:56 启动的旧版 `python.exe` 进程，需要关闭后重新用 `Mangatl.lnk` 或 `run.bat` 启动。
- 用户反馈字号仍然太小。`FONT_RATIO` 从 0.014 调到 0.018（1280 宽页面 18px 调到 23px），`MAX_FONT_PX` 从 22 调到 30，`MIN_FONT_PX` 从 12 调到 13；重新预览第 1、5、67 页确认字号和换行正常。

### 第四轮改进（2026-12-05 晚，快捷翻页）

- 用户提出左右边缘点击翻页或左键下一页/右键上一页，并担心与翻译框点击冲突。先给出交互方案，用户选择：只要左右边缘点击，右键不翻页；增加阅读方向切换开关。
- `app/page_view.py` 新增：
  - `previous_page_requested` / `next_page_requested` 两个信号。
  - 左右边缘各 20% 宽的翻页区域；用 `_block_at` 做文本框命中优先，点在文本框上不翻页。
  - 记录按下到松开的最大移动距离，超过 6px 视为拖拽平移，不翻页。
  - 边缘点击 150ms 冷却；编辑框模式下 `_page_zone` 返回空，禁用点击翻页。
- `app/main_window.py` 新增：
  - 将翻页信号接到现有 `previous_page` / `next_page`，第一页/最后一页给状态栏提示。
  - 视图菜单“从右往左阅读”开关，勾选后左边缘下一页、右边缘上一页；方向写入项目根目录 `settings.ini`，默认从左往右。
  - 打开文件夹时状态栏提示当前方向的边缘点击说明。
- 自动测试全部通过：右边缘下一页、左边缘上一页、右侧边缘内的文本框点击不翻页且正常固定译文、拖拽 60px 不翻页、编辑模式不翻页、从右往左映射正确、方向持久化、第一页边界提示、中间空白点击不翻页。
- 注意：用户当前仍开着旧版应用窗口，需要关闭后用 `Mangatl.lnk` 或 `run.bat` 启动新版。

### 第五轮改进（2026-12-05 晚，重新识别本页/本框）

- 用户询问“处理本页 / 处理全部 / 翻译全部”的区别，并希望在调整文本框后重新识别和翻译；随后要求增加两个入口。
- 处理菜单和工具栏新增“重新识别本页”“重新识别本框”，快捷键 `Ctrl+Shift+F5` / `Ctrl+Shift+F6`。
- 重识本页：`PipelineWorker` 增加 `redo_page` 模式，调用 `process_folder(redo=True, start=当前页, limit=1, translate=True)`。执行前弹确认，并把旧页 JSON 复制为 `.json.bak`。
- 重识本框：`PipelineWorker` 增加 `reocr_block` 模式和 `block_id` 参数，调用新的 `Pipeline.reocr_block`：
  - 整页跑一次文本检测，选取文本行中心落在当前 bbox 内的行；找不到时取与 bbox 重叠最多的原始块，最后回退到把 bbox 当单行 OCR。
  - 只更新当前块的行、文字、竖排标记、语言和字号；bbox 和其他块不动。
  - OCR 文字未变则保留原译文和人工标记；文字变化则清空译文、取消人工标记，并只翻译这个块；翻译失败只提示，不丢 OCR 更新。
- `PageView.active_block()` 返回编辑模式下选中的块，或普通模式下点击固定的块；没有活动块时提示先点击文本框。
- 测试：
  - UI 测试通过：无活动块时提示；重识本页调用 `redo_page` 并生成 `01.json.bak`；选中 b00 后重识本框调用 `reocr_block` 并备份。
  - 真实 CUDA 测试（页面副本）：b00 重识出 3 行文本，其他块不变；故意改坏 b00 文本后重识，文字变化触发自动翻译，`manual=false`；把 bbox 移动 +30/+30 后重识，bbox 保持新位置，其他块不变。
  - 真实 CUDA 重识本页（副本）：重新检测、OCR、翻译第 1 页成功。
  - 工具栏截图确认 7 个处理按钮在 1320 宽窗口内正常排布。
- 备份文件为 `<漫画目录>/.mangatl/pages/<stem>.json.bak`，每次重识覆盖同名备份；恢复时改回 `.json` 即可。

### 设计记录（2026-12-05 晚，未实现）

- 与用户讨论下一阶段改造：r34 交互 + 视觉精翻，已确认设计，代码尚未修改。
- 完整方案、决策、数据模型、API/prompt、实施顺序和测试清单写入 `PLAN.md`。
- 关键决策：去掉固定译文和独立编辑模式；翻译框 350ms 延迟并可点击编辑；识别框直接拖动、右下角手柄缩放；框线通过空白点击切换，隐藏后完全不交互；锁定框默认关闭；精翻自动应用 + 全局快照 Ctrl+Z；范围用打印式输入；精翻使用 `deepseek-flash` 只做日文 OCR 校正，再交给 DeepSeek 文本翻译；标准处理 thinking off，精翻先做 off/low 小批量试点；精翻覆盖所有块，不实现 ignored_regions。

### 第六轮改进（2026-12-05 深夜，r34 交互 + 视觉精翻实现）

- 按 `PLAN.md` 第 8 节完成全部主线：
  - 新增 `app/undo.py`：操作级页面快照撤销栈，最多 20 步；拖动、缩放、删除、编辑文字、精翻、重识本页/本框全部接入；页面原本无 JSON 时撤销会删除新文件。
  - 重写 `app/page_view.py`：去掉固定译文和独立编辑模式；翻译便签 350ms 延迟隐藏、可移入、可点击编辑；识别框直接拖动（5px 阈值）、右下角 10px 手柄缩放（左上角固定、最小 10px、页面内 clamp）；单击选中、Delete 删除、Esc 取消；空格空白点击切换框线并同步菜单；锁定框禁止拖动/缩放/删除但保留悬停和译文编辑；隐藏框线后条目不可见、不响应任何交互。
  - `app/tooltip.py` 改为 `QGraphicsObject`，提供 `hover_changed`/`clicked` 信号。
  - 新增 `core/ranges.py` 和 `app/ranges_dialog.py`：打印式页码范围、全角支持、`全部`、当前页/全部快捷填充、强制重做勾选。
  - 新增 `core/vision.py`：整页标注图（红框 + b00 编号，标签放在框外，长边 1536、JPEG 85）、多模态 prompt、`deepseek-flash` 客户端、JSON 重试、日文/中文校验、bbox 0-1000 映射与 clamp、IoU 去重、阅读顺序重排、签名。
  - `core/pipeline.py` 新增 `vision_folder`：无 OCR 页先跑标准处理；签名未变跳过；`.bak` 备份；只翻译变化/新增块；写入 `vision` 元数据和 token 用量；逐页失败继续。
  - `app/worker.py` 和 `app/main_window.py` 接入精翻本页/范围；菜单收纳为标准处理/精翻/修正；工具栏只留四个高频操作；新增 `Ctrl+F5`、`Ctrl+L`。
  - `core/types.py` 增加 `TextBlock.source/confidence` 和 `PageData.vision`，旧 JSON 兼容。
- API 实测（`GET /models`）：
  - 当前可用模型为 `deepseek-flash`（文本+图片）和 `deepseek-v4-pro`（文本）；`deepseek-chat` 仍可作为兼容别名，实际解析到 `deepseek-flash`。
  - 思考深度字段实际为 `reasoning_effort`，可取值 `none/minimal/low/medium/high/xhigh/ultra/max`；`off` 会被 422 拒绝，程序内 `off` 映射为 `none`。
  - 图片 data URL、`response_format=json_object`、`reasoning_effort` 同时工作正常。
- 视觉空内容处理：低思考深度偶发返回 `content` 为空；`_chat` 已把空内容当可重试失败并最多重试 3 次，`VISION_MAX_TOKENS` 提高到 16384。
- 验证：
  - `python -m compileall -q app core main.py cli.py scripts` 通过。
  - 新增 `tests/` 共 39 项：范围解析 7、视觉合并/校验/签名 13、撤销栈 4、页面交互 10、主窗口撤销接线 5；全部通过。
  - 真实视觉集成：第 1 页修正 6 块、新增 5 块、增量翻译 11 块，`.bak` 生成，第二次运行签名跳过。
  - 标准 CUDA 回归：复制第 1 页重新检测/OCR/翻译，11 块全部翻译。
  - off/low 试点（3 页）：off 单页约 2.4 秒，low 约 27-44 秒；low 会给原文添加不存在的“♥”，新增块被切成“コ/い/ヨ”等单字；默认保持 off。报告在 `reports/vision_pilot_2026-12-05/`。
- 清理：临时测试目录和预览图（`.tmp_*`）在完成前删除；试点报告保留。

### 第七轮改进（2026-12-05 深夜，用户反馈）

- 用户反馈与处理：
  1. 识别框改为黑色边框 + 米色半透明蒙版；右下角手柄移入框内。修复了 `QGraphicsPath` 默认奇偶填充导致手柄矩形被挖成洞、点击手柄不触发缩放的问题（改用 `WindingFill`）。
  2. 精翻新增块过多、画面杂乱、便签位置不准：
     - prompt 明确要求只报告对话框内文字或明显较大的文字，忽略很小拟声词和装饰字。
     - `merge_vision_result` 新增过滤：对话块要求面积占比 ≥ 0.0008 且短边 ≥ 12px；其他块要求面积占比 ≥ 0.0055 且短边 ≥ 36px；confidence < 0.45 过滤；相同新增文字只保留一次；重复 id、文本长度异常（> max(200, 原文×4)）拒绝。
     - 实测 3 页：第 1 页新增从 4 块降到 1 块（保留 102×115 大字），第 2 页从 9 块降到 0-1 块，第 3 页保留 1 个 204×43 的大标牌。
     - 便签布局改为下方/上方/左右两侧共 18 个候选，按“遮挡其他文本框面积 + 与源框重叠 + 方向偏好 + 距离”评分；高竖排框会优先放到侧边中部，不再一律放到框下方很远的位置。
  3. 两次返回结果异常：
     - 复现到 low 思考深度下 `content` 为空（`finish_reason=stop`）的情况，属于模型侧偶发异常。
     - `_request_and_parse` 的 JSON 重试从 2 次提高到 3 次；空内容在 `_chat` 内重试 3 次；低/高/最高思考深度仍失败时自动回退 off 再执行一次，并在页面 `vision` 元数据记录 `fallback=true`、状态栏汇总“N 页回退 off”。
     - 失败详情追加写入漫画目录 `.mangatl/vision_errors.log`，包含时间、文件名、思考深度和异常文本；JSON 解析错误会附带返回内容开头 300 字符，便于定位。
  4. 思考深度选项：处理 → 精翻 → 思考深度（off/low/high/max，互斥勾选），精翻范围对话框也增加下拉框；选择持久化到 `settings.ini` 的 `vision/thinking`。
  5. 漫画整理：素材现位于 `D:\.tempworkspace\tests\`，整文件夹移动后侧车 JSON 正常工作。`ProjectStore.load_page` 增加兼容：图片和同名 JSON 一起重命名、大小/mtime 一致时接受旧 JSON 并更新 `image` 字段。
- 验证：
  - `compileall` 通过；`tests/` 54 项全部通过（范围 7、视觉 18、撤销 4、页面交互 12、主窗口 5、存储 3、对话框 3、视觉客户端回退 2）。
  - 真实视觉管线（复制页）：off 下两页修正 9 块、过滤 2 块、新增 2 块、增量翻译 11 块，`.bak` 生成，无错误日志。
  - 原生 Windows Qt 渲染确认中文字体正常，新样式（米色蒙版/黑色边框/框内手柄）和竖排框侧边便签显示正常。
- 清理：`.tmp_style_*`、`.tmp_vision_verify` 已删除。

### 第八轮改进（2026-12-06，精翻集中修正已有文字）

- 用户反馈：精翻仍会标注过多抽象拟声词，希望更多集中在修正已识别文字；询问精翻逻辑文件和提示词位置。
- 提示词（`core/vision.py` 的 `SYSTEM_PROMPT`）重写为“首要任务是校正已有编号框”，新增文字只允许清晰可读的对话气泡或很大的标牌，明确禁止拟声词、手写效果字、装饰字、环境文字和抽象图形化文字，并要求没有补充时返回空数组。
- 新增块合并策略收紧：
  - 只接受 `dialogue`（含 speech/bubble 别名）或 `sign`；`sfx` 和未知类型直接丢弃。
  - 对话块：面积 ≥ 0.08%、短边 ≥ 12px、置信度 ≥ 0.6。
  - 标牌：面积 ≥ 1%、短边 ≥ 48px、置信度 ≥ 0.7。
  - 置信度缺失也视为不合格；同文本仍只保留一次。
  - `core/config.py` 增加 `VISION_ALLOW_NEW_BLOCKS`，设为 False 可完全关闭新增。
- 真实测试（`D:\.tempworkspace\tests\test` 3 页）：模型返回 0 个新增块，分别修正 6/3/6 块，符合“集中修正已有文字”的目标。
- 测试：新增 sfx/unknown/sign 过滤和关闭新增的用例，`tests/` 共 58 项全部通过。
- 代码位置：提示词在 `core/vision.py` 顶部；合并规则在同文件 `merge_vision_result`；编排在 `core/pipeline.py` 的 `vision_folder`；阈值在 `core/config.py`。

### 第九轮改进（2026-12-06，提示词逻辑讨论后）

- 用户指出“已有框即使识别错得很厉害也要修正”过于绝对，并询问模型是否会修改已有框位置/大小；讨论后确认：应表达“图像优先于 OCR”，但必须允许“看不清就不猜”。
- 提示词改为条件式：能清楚读出就按图像改写；看不清、被遮挡、不是文字或无法判断时返回空字符串；confidence 表示把握程度。删除“即使识别错得很厉害也要修正”的绝对表述。
- 已有框增加置信度门槛 `VISION_EXISTING_MIN_CONFIDENCE = 0.40`：文字变化且 confidence 低于 0.40 时保留原 OCR/译文/manual；状态栏汇总“低置信未改 N 块”。confidence 缺失时按可应用处理。
- 新增块策略从单一保守规则扩展为 `VISION_NEW_BLOCK_MODE`：
  - `off`：完全不新增。
  - `conservative`（默认）：对话 0.08%/12px/0.6，标牌 1%/48px/0.7。
  - `balanced`：对话 0.05%/10px/0.5，标牌 0.5%/36px/0.6。
  - `VISION_ALLOW_NEW_BLOCKS=False` 仍是优先级更高的总开关。
- 确认模型边界：已有框的 bbox/lines 不会被视觉模型修改；`kind`/`vertical` 会更新；新增框的位置和大小由模型 bbox 决定，经映射、clamp、最小 12px、IoU 去重和策略过滤后创建。
- 真实测试（3 页）：分别修正 6/4/6 块；前两页返回 0 个新增块，第 3 页 1 个新增候选被过滤。
- 测试：新增已有框低置信度、`off` 模式、`balanced` 对话/标牌用例，`tests/` 共 62 项全部通过。

### 第十轮改进（2026-12-06，重复框清理）

- 用户询问已有 OCR 的多余抽象拟声词和重复框是否会被精翻处理；确认当前精翻只改文字、不删除/合并已有框。随后要求实现重复框清理。
- `core/vision.py` 新增 `dedupe_existing_blocks(page)`：
  - 两个非隐藏已有框 IoU ≥ `VISION_DEDUPE_MIN_IOU`（默认 0.70），且文字完全相同、相似度 ≥ `VISION_DEDUPE_TEXT_SIMILARITY`（默认 0.90），或其中一个为空（`VISION_DEDUPE_ALLOW_EMPTY_TEXT`）时，判定为重复。
  - 保留优先级：`manual` > 有译文 > 有文字 > 面积更大；两个都是 manual 时跳过，避免删除用户手工编辑的框。
  - 被删框的文字、`lines`、方向、语言、字号、kind 会合并到保留框；译文在文字相同或保留框原本无文字时也合并。
  - 删除后重新计算 `order`；返回 `removed`、`removed_ids`、`merged_ids`、`needs_translation_ids`。
  - 总开关 `VISION_DEDUPE_EXISTING_BLOCKS`，默认开启。
- `core/pipeline.py` 在 `merge_vision_result` 之后、翻译变化块之前调用清理：
  - 清理后把 `needs_translation_ids` 并入待翻译集合。
  - 汇总新增 `duplicates_removed`，状态栏显示“合并重复框 N 个”。
  - 清理发生在 `.bak` 和页面快照之后，整次精翻仍可 Ctrl+Z 撤销。
- 测试：
  - `tests/test_dedupe.py` 9 项：同文字高 IoU、空框、不同文字、低 IoU、双 manual、manual 优先、译文合并、隐藏框、配置关闭。
  - `tests/test_vision_pipeline.py` 1 项：伪造视觉返回，验证精翻流程删除重复框、保留译文、生成 `.bak`、汇总 `duplicates_removed=1`。
  - `tests/` 共 72 项全部通过。
- 限制：只清理高 IoU 且文字相同/高度相似的框；不同文字、低 IoU、双 manual、隐藏框保留；已有页面需要重新执行精翻（可勾选强制重做）才会清理。

### 第十一轮改进（2026-12-06，上次目录记忆 + 仓库上传）

- 用户明确“回到上次位置”是指点击“文件 → 打开文件夹”时，文件选择框不应总是从 `C:\Users\19708` 开始，而应回到上次打开的目录（例如 D 盘目录）。
- `app/main_window.py`：
  - 启动时从 `settings.ini` 读取 `paths/last_folder`。
  - `open_folder` 把该目录传给 `QFileDialog.getExistingDirectory`；目录不存在时向上寻找最近存在的父目录，最后回退到用户主目录。
  - `load_folder` 成功打开有效图片文件夹后写入 `paths/last_folder` 并 `sync()`。
- 测试隔离：`tests/test_main_window.py` 把 `config.SETTINGS_FILE` 指向每个测试的临时目录，避免测试在项目根目录生成 `settings.ini`。
- 新增测试：上次目录写入并可被新窗口读取、打开对话框收到正确起始目录、失效目录回退到存在的父目录；`tests/` 共 74 项全部通过。
- Git/远程：
  - 本地 `git init -b main`，添加 `.gitignore`，排除 `.venv`（5.6G）、`models`（500M）、`reports`、`.mangatl`、`settings.ini`、`key.txt`、`*.lnk`、缓存和日志；vendor 仅保留源码，排除示例图片和 Microsoft 字体。
  - 暂存 65 个文件，约 0.55 MB；密钥扫描无命中；提交 `c5feddd Initial commit: Mangatl 漫画翻译阅读器`，未添加 Claude 贡献者信息。
  - 通过 GitHub API 在 `EasonZG` 下创建公开仓库 https://github.com/EasonZG/Mangatl 并推送 `main`。
  - 本机全局 Git 代理指向未监听的 SOCKS `127.0.0.1:7892`；本次推送临时使用 `http://127.0.0.1:7890`，未修改全局配置。

### 第十二轮改进（2026-12-06，文件对话框起始父目录）

- 用户反馈：上次目录记忆应改为从上次打开漫画目录的**父目录**开始，这样同一父目录下有多个漫画子目录时，看完一篇可以直接选择下一篇。
- `app/main_window.py` 的 `_dialog_start_dir` 改为取 `Path(self._last_folder).parent`，仍保留逐级向上寻找存在目录和回退用户主目录的逻辑。
- 测试：
  - 主窗口打开文件夹后，新建窗口的 `_dialog_start_dir()` 返回上次目录的父目录；
  - `QFileDialog.getExistingDirectory` 收到父目录；
  - 嵌套 `series/vol1` 返回 `series`；
  - 父目录不存在时回退到最近存在的上级目录。
  - `tests/` 共 75 项全部通过。
- 文档同步更新 README/HANDOFF。

