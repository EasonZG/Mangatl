# Mangatl

本地漫画翻译与阅读器：打开一个图片文件夹，自动检测日文文本、OCR、调用 DeepSeek 翻译成简体中文，在原图上悬停文本框查看译文；可选视觉精翻用 `deepseek-flash` 校对日文原文并找出漏检文字。

源码仓库：https://github.com/EasonZG/Mangatl

## 功能

- 图片文件夹直接打开，按文件名自然排序。
- comic-text-detector 检测文本框与文本行，manga-ocr 做行级日文 OCR。
- DeepSeek 按页翻译，带上一页上下文，结果缓存到磁盘。
- 悬停识别框显示译文便签，鼠标离开约 350ms 后隐藏；移入便签保持显示。
- 点击译文便签打开编辑对话框，可修改 OCR 原文和中文译文；保存后可 Ctrl+Z 撤销。
- 识别框直接拖动移动；右下角半透明手柄拖动缩放，左上角固定；框线为黑色细边框加米色半透明蒙版，在明暗画面上都容易辨认；手柄完全位于框内。
- 单击识别框选中，Delete 删除；Esc 取消选中并隐藏译文。
- 点击页面空白显示或隐藏框线；隐藏后完全不响应悬停、拖动、缩放和删除，再点空白恢复。左右边缘仍优先翻页。
- 视图菜单“锁定框”（Ctrl+L）可禁止拖动、缩放和删除，但保留悬停译文和点击译文编辑。
- 全局操作级撤销：拖动、缩放、删除、编辑文字、重新识别、精翻都可用 Ctrl+Z 撤销；每个操作最多保留 20 步。
- 标准处理：检测 → manga-ocr → DeepSeek 文本翻译，默认关闭思考（`reasoning_effort=none`）。
- 视觉精翻：把带框编号的整页图发给 `deepseek-flash`，按编号校正日文并找出漏检文字，只翻译变化/新增的块；自动应用，页面快照可撤销。
- 精翻范围：支持 `1-5, 8, 10-12`、全角数字/逗号、`全部`，可勾选强制重做；签名未变的页面默认跳过。
- 保留“重新识别本页/本框”，归入“处理 → 修正”子菜单。
- 翻页时保留缩放比例和画面位置；点击左右边缘空白翻页，视图菜单可切换“从右往左阅读”。
- 自动优先使用 NVIDIA GPU（CUDA），没有 CUDA 时回退 CPU。
- 每页结果保存在漫画目录的 `.mangatl/pages/*.json`，可随文件夹迁移。

## 视觉精翻

流程：

```text
已有框/初始 OCR（没有则先跑标准检测+OCR）
  → 生成带 b00 编号的整页图
  → deepseek-flash 按编号修正日文 + 找漏检文字/位置
  → 合并到页面 JSON
  → 变化/新增块交给 DeepSeek 文本翻译
  → 自动保存；Ctrl+Z 撤销整次操作
```

- 视觉模型默认 `deepseek-flash`，思考深度默认 `off`（发送时映射为 `reasoning_effort=none`）。可在“处理 → 精翻 → 思考深度”或精翻范围对话框里切换，选择会保存到 `settings.ini`。
- 精翻以修正已有文本框为主。提示词要求模型按图像核对，看不清、被遮挡或不是文字时返回空字符串，不强行猜测；已有框的文字变化如果模型置信度低于 0.4，会保留原 OCR。
- 新增块默认 `conservative`：只补充清晰对话气泡和很大标牌，不新增拟声词、手写效果字和装饰字。对话块要求面积占比 ≥ 0.08%、短边 ≥ 12px、置信度 ≥ 0.6；标牌要求面积占比 ≥ 1%、短边 ≥ 48px、置信度 ≥ 0.7；同一段新增文字只保留一次。
- 新增策略可在 `core/config.py` 的 `VISION_NEW_BLOCK_MODE` 切换：`off` 完全不新增、`conservative` 默认、`balanced` 放宽到较小对话和中等标牌；`VISION_ALLOW_NEW_BLOCKS=False` 是优先级更高的总开关。
- 精翻合并后会自动清理已有重复框：两个框 IoU ≥ 0.7，且文字相同、相似度 ≥ 0.9，或其中一个是空框时，只保留一个。保留优先级为 `manual` > 有译文 > 有文字 > 面积更大；被删框的文字/译文会合并到保留框。两个都是 manual 的框不会自动删除。阈值在 `core/config.py` 的 `VISION_DEDUPE_*`，可用 `VISION_DEDUPE_EXISTING_BLOCKS=False` 关闭。
- 精翻元数据写入页面 JSON 的 `vision` 字段，包括模型、思考深度、提示词版本、签名和 token 用量；如果模型返回异常并回退到 off，会额外记录 `fallback`。
- 签名一致且未勾选“强制重做”时跳过该页；编辑框或 OCR 文字后签名自然变化。
- 每次精翻前会把旧 JSON 备份为 `.json.bak`。
- 批量精翻作为一个撤销操作，Ctrl+Z 一次恢复整批页面。
- 视觉请求失败时最多重试 3 次；低/高思考深度仍失败会自动回退 off 再试一次。失败详情会追加到漫画目录下的 `.mangatl/vision_errors.log`。

思考深度试点（3 页，off 与 low 对比）结论：

| 深度 | 单页耗时 | 表现 |
| --- | --- | --- |
| off | 约 2.4 秒 | 修正准确，漏检定位合理 |
| low | 约 27 到 44 秒 | 会给原文添加并不存在的“♥”，新增块被切成单字，质量不稳定 |

默认保持 `off`。完整对比表和疑难块裁剪图在 `reports/vision_pilot_2026-12-05/`，可用 `scripts/test_vision_thinking.py` 换页面批次重跑。

注意：视觉精翻会把整页图片发送到 DeepSeek；标准文本翻译只发送日文文本。设置对话框和本文件均已提示这一点。

## 环境

- Windows 10/11
- Python 3.13
- 首次运行需要联网下载模型；之后可离线识别和阅读，翻译和精翻仍需联网。

## 安装

```bat
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
```

或者使用 uv：

```bat
uv pip install --python .venv\Scripts\python.exe -r requirements.txt
```

CUDA 版 torch 不在 PyPI 上，需要从 PyTorch 专用索引安装：

```bat
.venv\Scripts\python.exe -m pip install torch==2.9.1+cu128 torchvision==0.24.1+cu128 --index-url https://download.pytorch.org/whl/cu128
```

安装后程序会自动检测 `torch.cuda.is_available()` 并使用 GPU。要强制使用 CPU，设置环境变量 `MANGATL_DEVICE=cpu`。

模型放在 `models/` 下：

- `models/comictextdetector.pt`
- `models/manga-ocr-base/`（config.json、pytorch_model.bin、vocab.txt 等）

检测器源码在 `vendor/comic-text-detector-master/`。

## API key

按以下顺序查找 DeepSeek API key：

1. 设置对话框里填写，并可保存到 Windows 凭据管理器。
2. 环境变量 `DEEPSEEK_API_KEY`。
3. 程序目录、工作目录或 `%LOCALAPPDATA%\Mangatl` 下的 `key.txt`。
4. 环境变量 `MANGATL_KEY_FILE` 指向的文件。

## 使用

```bat
run.bat
```

也可以双击项目根目录的 `Mangatl.lnk`，启动时不会出现控制台窗口。`run.bat` 已改用 `pythonw` 启动，窗口会在启动后立即关闭；双击 `.bat` 时 Windows 仍可能闪一下控制台，这是批处理本身的限制，用快捷方式可以完全避免。

1. 打开图片文件夹。文件选择框会从上次打开的漫画目录的父目录开始，方便在同一父目录下直接选择下一篇；上次目录保存在 `settings.ini` 的 `paths/last_folder`，目录或其父目录失效时回退到最近存在的上级目录或用户主目录。
2. 点击“处理本页”或“处理全部”。首次会加载检测和 OCR 模型。
3. 鼠标悬停到识别框上查看译文；移入译文便签可保持显示，点击便签打开编辑。
4. 直接拖动识别框移动；拖右下角手柄缩放；单击选中，Delete 删除。
5. 点击页面空白处显示/隐藏框线；隐藏后不再响应框和译文，点击空白恢复。
6. 需要防误触时勾选“视图 → 锁定框”（Ctrl+L）。
7. 识别不好时优先用“重新识别本框”：先单击选中框，再执行；整页重来用“重新识别本页”。两者都会备份 `.json.bak`。
8. OCR 仍有漏字或拟声词错误时，用“精翻本页”或“精翻范围…”让视觉模型校对日文；新增块默认只保留对话和较大的文本。思考深度可在“处理 → 精翻 → 思考深度”里切换；结果自动应用，Ctrl+Z 可撤销。
9. “翻译全部”只对已有 OCR 结果的页面重新翻译，不重新识别。
10. 任何拖动、缩放、删除、文字编辑、精翻和修正操作都可以 Ctrl+Z 撤销。

菜单结构：

```text
处理
  标准处理
    处理本页 / 处理全部
  精翻
    精翻本页 / 精翻范围…
  修正
    重新识别本页 / 重新识别本框 / 翻译全部
  停止
```

工具栏只保留：处理本页、处理全部、精翻本页、停止。

快捷键：

- `Ctrl+O` 打开文件夹
- `F5` 处理本页，`Ctrl+Return` 处理全部
- `Ctrl+F5` 精翻本页
- `Ctrl+T` 翻译全部
- `Ctrl+Shift+F5` 重新识别本页，`Ctrl+Shift+F6` 重新识别本框
- `Ctrl+Z` 撤销
- `L` 显示/隐藏识别框，`Ctrl+L` 锁定/解锁框
- `Delete` 删除选中框，`Esc` 取消选中并隐藏译文
- `PageUp` / `PageDown` 翻页，翻页保留缩放和位置
- 点击页面左/右边缘空白处：上一页/下一页
- 视图菜单“从右往左阅读”：切换后右边缘上一页、左边缘下一页
- `Ctrl+0` 适应页面，`Ctrl+1` 适应宽度
- `Ctrl+滚轮` 缩放，拖拽平移

阅读方向保存在项目根目录的 `settings.ini`，首次切换时创建；删除该文件会恢复默认的从左往右。打包后该文件位于 `%LOCALAPPDATA%\Mangatl\settings.ini`。框线显示和锁定状态只在本次运行内有效，重启后恢复显示、不锁定。

“重新识别本页”会重新检测整页，手工调整的框位置、删除的框和手工文字都会被替换；旧结果备份在同目录的 `.json.bak`。“重新识别本框”以当前框为区域重新 OCR，只更新这个框：文字没变就保留原译文，文字变了就清空并自动翻译这个框；其他框和人工译文不受影响。重识本框仍会为定位文本行而跑一次整页检测，所以需要几秒钟。

译文便签的字号 = 页面宽度 × `FONT_RATIO`，再限制在 `MIN_FONT_PX` 到 `MAX_FONT_PX` 之间。默认 `FONT_RATIO = 0.018`，1280 宽页面为 23px；想整体放大就调大 `FONT_RATIO`，如果页面很宽、字不再变大，再同步调大 `MAX_FONT_PX`。`MAX_WIDTH_RATIO` 只控制便签最大宽度和换行，`PADDING_RATIO` 只控制内边距，两者都不改变字号。常量都在 `app/tooltip.py` 顶部。

## 单独验证一页

可以用下面的脚本检查某一页的检测和 OCR 质量，它会打印每个文本块的 OCR 与译文，并在漫画目录的 `.mangatl/debug/` 下生成带框线预览和文本报告：

```bat
.venv\Scripts\python.exe scripts\test_one_page.py "D:\manga\volume1"
```

## 视觉精翻试点

```bat
.venv\Scripts\python.exe scripts\test_vision_thinking.py --folder "D:\manga\volume1" ^
  --pages 1-5 --levels off,low --output reports\vision_pilot
```

脚本不会修改原页面 JSON；输出汇总表、逐块对比和疑难块裁剪图。换不同页面批次多跑几次，再决定是否调整 `core/config.py` 中的 `VISION_THINKING_LEVEL`。

## 命令行

```bat
.venv\Scripts\python.exe cli.py info --folder "D:\manga\volume1"
.venv\Scripts\python.exe cli.py process --folder "D:\manga\volume1" --limit 3
.venv\Scripts\python.exe cli.py translate --folder "D:\manga\volume1"
```

`process` 会在 `.mangatl/debug/` 生成带框线的预览图和文本报告，便于检查检测与 OCR 质量。视觉精翻目前只提供图形界面和试点脚本入口。

## 测试

```bat
.venv\Scripts\python.exe -m unittest discover -s tests -v
```

无头运行 UI 测试：

```bat
set QT_QPA_PLATFORM=offscreen
.venv\Scripts\python.exe -m unittest discover -s tests -v
```

## 数据格式

```json
{
  "schema": 1,
  "image": "001.jpg",
  "width": 1280,
  "height": 1793,
  "engine": {"detector": "comic-text-detector", "ocr": "manga-ocr-base"},
  "translation": {"model": "deepseek-chat", "prompt_version": 3, "at": "..."},
  "vision": {
    "model": "deepseek-flash",
    "thinking_level": "off",
    "prompt_version": 1,
    "at": "...",
    "signature": "...",
    "input_tokens": 1853,
    "output_tokens": 548
  },
  "blocks": [
    {
      "id": "b00",
      "bbox": [990, 50, 1180, 395],
      "text": "前略おふくろ様\n晴れてあたしは\n高校に入学できました",
      "translation": "前略，妈妈。\n托您的福，我考上了高中。",
      "vertical": true,
      "language": "ja",
      "kind": "speech",
      "manual": false,
      "source": "vlm",
      "confidence": 0.95,
      "lines": [{"bbox": [1000, 60, 1040, 380], "quad": [[1000, 60]], "text": "..."}]
    }
  ]
}
```

`source` 为 `manga-ocr`、`vlm` 或空字符串；`confidence` 为视觉模型给出的 0 到 1 置信度。旧页面 JSON 缺少这些字段时按默认值读取。

## 项目结构

```text
mangatl/
  app/                  PySide6 界面：主窗口、页面视图、译文便签、撤销栈、范围对话框
  core/                 检测、OCR、翻译、视觉精翻、存储、管线
  vendor/               comic-text-detector 源码
  models/               本地模型
  scripts/              单页验证、视觉思考深度试点
  tests/                范围解析、视觉合并、撤销、页面交互测试
  reports/              试点报告（可选保留）
  cli.py                命令行入口
  main.py               图形界面入口
  run.bat               Windows 启动脚本（pythonw，无持续控制台）
  Mangatl.lnk           无控制台启动快捷方式
```

## 当前状态

- 标准流程、r34 风格交互、全局撤销、范围解析、视觉精翻和批量精翻均已完成。
- “打开文件夹”对话框从上次打开目录的父目录开始，路径保存到 `settings.ini` 的 `paths/last_folder`。
- 自动测试 75 项通过：范围解析、视觉合并/过滤/回退/置信度、重复框清理、签名、撤销栈、页面交互、便签布局、对话框、存储、主窗口撤销接线、上次目录记忆。
- 真实 CUDA 标准流程回归通过：单页检测、OCR、翻译 11 块全部完成。
- 真实视觉精翻（条件式提示词，3 页）通过：分别修正 6/4/6 块；前两页模型没有返回新增块，第 3 页的 1 个新增候选被过滤。
- off/low 试点完成，默认选择 off，报告在 `reports/vision_pilot_2026-12-05/`。
- 测试卷 67 页此前已全部处理完成；旧页面 JSON 可直接读取。
- 尚未打包为独立 exe。

## 已知限制

- comic-text-detector 与 mokuro 均为 GPLv3。自用没有问题；如果要分发修改后的程序，需要遵守 GPLv3。
- manga-ocr 模型为 Apache-2.0，但训练数据 Manga109s 另有使用条款，分发前需确认。
- CPU 推理速度约每页数秒到十几秒；有 NVIDIA 显卡可后续换 CUDA 版 torch。
- OCR 对拟声词、艺术字、手写体不可避免地出错，需要人工修正。
- 视觉精翻仍可能读错拟声词、返回不准确 bbox、添加原文没有的符号（试点中 low 会给台词加“♥”），或把同一拟声词拆成多个单字块；自动应用依赖 `.bak` 和 Ctrl+Z 兜底。
- 新块 bbox 可能较粗，需要手动拖动/缩放；与现有框 IoU 超过 0.5 的新块会被当作重复跳过。
- 精翻会覆盖所有块的 OCR；文字变化时会清空并重译，可能覆盖人工译文。这是已确认的“全部覆盖”策略。
- 删除的框可能在精翻时被重新识别回来；没有 ignored_regions 保护。
- 精翻默认不新增拟声词；如果模型误把拟声词标成对话，仍可能被补充。新增模式与阈值在 `core/config.py`，可切换为 `off` 或把 `VISION_ALLOW_NEW_BLOCKS` 设为 `False` 完全关闭。模型给出的 bbox 仍可能不精确，需要手动拖动/缩放。
- 已有框的文本变化需要模型给出置信度且不低于 0.4；置信度缺失时仍会应用。模型对“看不清”的判断不是绝对可靠，仍可能误改，重要页面建议对照 `.bak` 和 Ctrl+Z 检查。
- 重复框清理只处理 IoU 高且文字相同/高度相似（或其中一个为空）的框；文字差异较大、IoU 较低、两个都是 manual 的框不会被自动删除。清理只在精翻成功处理后执行，已有页面需要重新执行精翻（可勾选强制重做）才会应用；删除结果可用 Ctrl+Z 或 `.bak` 恢复。
- 框线隐藏后完全不交互，包括不显示译文；点击页面空白恢复。
- 便签位置会在下方、上方、左右两侧候选中优先避开文本框，但无法判断画面留白；极端情况下仍可能盖住部分画面。
- 便签字号随页面缩放；如果希望固定屏幕字号，需要另加设置项。
- 边缘翻页区域没有常显箭头提示；文本框覆盖边缘时该位置优先响应文本框。
- 视觉精翻的 token/费用以实际账单为准；批量前不提供精确预估，只在完成后显示 token 用量。
- 锁定/框线状态不持久化，重启后恢复显示且不锁定；精翻思考深度会保存到 `settings.ini`。
- 整个漫画文件夹移动不影响侧车 JSON；如果同时重命名图片和同名 JSON，应用在文件大小/mtime 一致时也会接受。只改图片名而不改 JSON 名时，应用无法通过文件名找到旧侧车，需要手动对应改名或重新处理。
- Windows 双击 `.bat` 仍可能闪一下控制台；`Mangatl.lnk` 可以完全避免。

## 兼容性说明

如果再次出现 `module numpy has no attribute ...`，说明 vendor 代码里还有 NumPy 2 已移除的别名。当前已修复：

- `np.bool8`、`np.float_` → 改用现有类型；
- `np.int0` → `np.int64`。
