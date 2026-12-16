# Task State

> **本文件是 Agent 工作流的一部分，不是可选的草稿**：
> 任务开始（定契约前）由主 Agent 填「基本信息 / 接口契约 / 文件所有权 / 验收命令」；
> 实现与自测后填「测试结果 / 截图路径」；Reviewer 回填「Reviewer 结论」；
> 收尾时写「变更记录 / 未决问题」。**每轮任务结束必须更新，不要留空占位。**
>
> 字段说明与仓库约定见 `AGENTS.md`；前端 token 见 `.github/agents/memory/design-system.md`。

## 基本信息
- 任务类型: `fix`（移除胶囊条右缘 10px 内收；主程序小组件错位已修复）
- 风险等级: **medium**（胶囊宽度/锚点/遮罩/迷你缩放都读 `uiWidth`；改动小但影响整条显示宽度）
- 目标: 删除 `UI_RIGHT_INSET = 10`，`uiWidth` 恢复为主程序小组件总宽；三种锚点下胶囊左右缘与主程序小组件
  对齐；隐藏位移动画、迷你 0.7 缩放、mask、右键菜单锚点均跟随 `uiWidth` 自动生效。
- 上一轮（设置窗口显隐 + 躲全屏自动隐藏）见「变更记录」2026-12-15 第一条。


**风险等级判定（本仓库口径）**
- `low`：纯文案、单个 QML 常量微调、`_dev/` 测试脚本改动。
- `medium`：单个 QML 组件布局/配色/动画；不触碰 `_tf_*` / `_ax_*` / `_pf_*` 的后端小改。
- `high`：`main.py` 里的图形/坐标系/多页/存储路径；`main.py` 与 QML 的接口（`@Property`/`@Slot`）；
  文件管理页这类会读写用户数据的模块。

## 接口契约
- `main.py` 删除 `UI_RIGHT_INSET` 常量与注释；`LessonsBackend.uiWidth` 恢复为 `max(self._ui_width, 1)`。
- `_ui_width` 仍是主程序小组件总宽（`_update_widgets_width` 的变更检测、`update_position` 的锚点换算不变）；
  QML（`LessonsDisplay` / `FullScreenWindow` / `RightClickMenu` / mask / hover 输入层）全部读 `uiWidth`，
  不再有“右缘少 10px”的派生值。
- 三种锚点：左缘 `x` 按总宽算，右缘 = `x + uiWidth`；贴边隐藏滑出位置仍用 `_ui_width`，不受影响。
- 无 `@Slot`/`@Property`/QML 接口变化；无数据/存储/图形变化。

## 文件所有权
| 文件/目录 | 主责Agent | 状态 |
|---|---|---|
| `main.py`（删除 `UI_RIGHT_INSET`、`uiWidth` 恢复总宽） | Orchestrator | 完成 |
| `_dev/_verify_shapes.py`（[40] 改为断言不再内收、三种锚点右缘 = 左缘 + 总宽） | Orchestrator | 完成 |
| `AGENTS.md` / `TASK_STATE.md` / `docs/CHANGELOG-unreleased.md` / `.github/agents/memory/index.md` | Orchestrator | 完成 |


> 约定：同一文件同一时间只能有一个写者；Reviewer/Explorer 永远只读。

## 验收命令
- 语法：`python -m py_compile main.py`
- 回归（六套，缺一不可）：
  `_dev/_verify_shapes.py`、`_dev/_verify_shapes_qml.py`、`_dev/_verify_bugfix.py`、
  `_dev/_verify_fix3.py`、`_dev/_verify_memory.py`、`_dev/_verify_solid.py`
- 像素一致性（前端必跑）：`_dev/_render_menu.py`（要求「差异采样点: 0」+ 墨量比 ≈1.000）
- 前端截图：`DM_SHOT=1` + `_dev/_verify_shapes_qml.py` → `_dev/_dev_out/datamanager*.png`
- 安装副本同 步：`Copy-Item` 到 `plugins\com.yersmagit.lessonsdisplayer\` + 逐文件 MD5 校验
  （2026-10-31 起**无例外文件**：`ShapeMenu.qml` 的 `chipRow.spacing` 已定稿为 0 并同步进源码）
- **不要**执行 `git commit` / `git push` / `git tag`（由仓库作者完成）

## 探索结论
- 是否已完成: yes
- 摘要:
  - 笔迹中心线 = **向心 Catmull-Rom（α=0.5）→ 三次贝塞尔**，逐段精确穿过采样点；
    原先控制臂长按教科书 CR（等距时 = 弦长/3，对应约 55°~60° 弧），在书写常见的 90°~120°
    弯道上会“贴着折线走”，观感偏保守。
  - 改为臂长乘 **1.3**（等距 ≈0.43 弦长，贴合 ~115° 弧的理想三次贝塞尔）；同时把防打结
    钳制上限 0.55→0.70（放大后仍限制相对弦偏离 <0.53 弦长，不可能回环）。只放大控制臂，
    **不增加采样点、不改变几何精度**，因此不增加跟手延迟。
  - 延迟实测（本机 offscreen，1536x960，n=点数）：
    `_redraw_active` 每帧 ≈1.9ms（n=30）→ 2.6ms（240）→ 4.0ms（480）→ 6.6ms（960）；
    其中整幅 `QImage.copy()` 固定 0.9ms，perfect-freehand 轮廓重建随 n 线性增长
    （0.4ms@30 → 5.0ms@960；活动笔划 `id is None` 不缓存）；画布 3840x2160 时同样 n=240
    的 `_redraw_active` 需 8.4ms（仅 copy 就 6.4ms）。
  - 其它主要延迟因素：每次 move 都重建**整条活动笔划**轮廓（O(n)）；每次 move 都改
    `Image.source` → Qt 重新上传**整幅**画布纹理（1920x1080 约 8MB/帧、4K 约 33MB/帧）；
    `imageVersionChanged` 同时通知 21 个属性；Qt `MouseArea` 逐事件同步进 Python，没有按
    帧合并/丢帧；`MouseArea` 拿不到数位板压力、Windows 笔输入走兼容鼠标事件。
- 关键文件/行号: `main.py` `_CR_ALPHA/_CR_ROUNDNESS/_CR_ARM_LIMIT`（128-138）、
  `_cr_bezier`（166）、`_cr_segments`（229）、`_stroke_path`（284）、
  `_stroke_dense_points_p`（306）、`_build_stroke_outline`（3064）、
  `WhiteboardBackend.moveStroke`（4952）、`_redraw_active`（4492）、
  `qml/SpecialModeWindow.qml` 的 `whiteboardImg.source`（42）与 `drawingArea`（264）
- 基线: HEAD `31ddd4e`（2026-10-31「feat: 设置页新增撤销栈步数上限」，未推送）；
  本轮改动在其上、**尚未提交**

## 测试结果
- 六套回归：断言全部「FAILED: 无 —— 全部通过」；`py_compile` = 0。
  （`_verify_shapes.py` 仍在断言全 PASS 后析构退出 `-1073740791`，属既有基线问题。）
- `_verify_shapes.py` **[40] 改为“不再内收”断言**：
  - `[40a]` `main` 不再有 `UI_RIGHT_INSET` 常量；
  - `[40b/40c]` `bottom_left` / `bottom_right` / `bottom_center` 三种锚点下 `uiWidth == 300`（总宽），
    左缘 x 仍按总宽算，右缘 = 左缘 + 300（与主程序小组件对齐）。
- 上一轮的 [9b]（设置窗口显隐）、[S8e/f/g]（flags/窗口高度内收）、[S9a/b]（设置开合通知）断言均保持通过。
- 时间: 2026-12-16


## 截图路径（前端）
- 无（本轮不改运行时代码/界面）。打包内容以「测试结果」的模拟产物清单为准。

## Reviewer 结论
- 状态: 未派发（打包模拟 + `git check-ignore` 自测）
- 阻断项: 无
- 放行条件: 模拟打包产物不含 AGENTS/TASK_STATE、libs 仅 perfect_freehand（已满足）。

## 未决问题
- 躲全屏检查依赖主程序 `AutoHideTask.is_window_fullscreen` 目前的 **2px 容差**（一般模式窗口高度少 6px）。
  若主程序未来改成别的判定方式（如枚举所有窗口、改容差、只看最大化），需同步复核；新版已引入
  `_fullscreen_window` 记忆逻辑，但高度不足仍不会被判全屏。
- `libs/_sqlite3_fallback/` 绑定 CPython **3.12 x64**（`_sqlite3.pyd.bin` + `sqlite3.dll`）。将来主程序若升级
  Python 大版本（如 3.13），需要同步替换这份回退；新版主程序自带 sqlite3，不受影响。
- 本地安装副本 `plugins\com.yersmagit.lessonsdisplayer\libs\` 仍是旧包内容（含 SDK/pydantic/click 约 8MB）；
  下次发版重新安装后会被新包替换。若现在想瘦身，可手动删除该副本 `libs/` 下除 `perfect_freehand` 外的目录。
- `.git-cliff.toml` 目前仍会打进包（CI 后续步骤要读它）；如也要排除，可在打包前把它复制到 `$RUNNER_TEMP`
  再删除，并把 git-cliff 的 `--config` 指向临时文件（本轮未改，避免动 CI 依赖）。
- **稀疏快速笔迹的"折线感"（已排查，根因在输入侧）**：副本当前页每笔只有 3~19 个采样点
  （中位间距 47~177px、最长 388px）。采样点之间本来就是直线，任何重建都无法凭空补出弯曲；
  渲染忠实于 CR 曲线（顶点切线夹角 0.000°）。之所以这么稀，是**每来一个 move 就整条重画**
  （轮廓重建 + 整幅 `QImage.copy()` + 整幅纹理重传）→ 事件循环忙时 **Windows/Qt 会把
  中间的鼠标移动合并丢掉**。要根治只能降单帧成本（增量重绘 / 活动笔划独立小图层），
  或改用 `QTabletEvent`/原生 Windows Ink 取笔输入。
  注：本工作区的 `main.py` 目前**没有**上一轮的重绘节流改动（已被回退），
  所以这条仍未缓解。
- **笔迹跟手/延迟**——按影响从大到小：
  1. 每个 move 都重建**整条**活动笔划的 perfect-freehand 轮廓（`id is None` 不缓存，O(n)）：
     `_redraw_active` 1.9ms@30 点 → 6.6ms@960 点（1536x960）；4K 下 n=240 就 8.4ms。
  2. 每个 move 都 `_base.copy()` 整幅画布：0.9ms@1536x960、6.4ms@4K。
  3. 每个 move 都改 `Image.source` → Qt 重新上传整幅画布纹理：1920x1080 约 8MB/帧、
     4K 约 33MB/帧。
  4. `imageVersionChanged` 同时通知 21 个属性（多数是形状工具用）。
  5. `MouseArea` 拿不到数位板原生压力（压力靠速度模拟）。
  6. `MouseArea` 拿不到数位板原生压力（压力靠速度模拟），Windows 笔输入走兼容鼠标事件；
     若要更低延迟/真实压感，需要 `PointerHandler` / `QTabletEvent` 甚至原生 Windows Ink。
  7. `_v2c`/`_c2v` 本身只是算术；缩放 ≠1 时 `_apply_view` 打开 `SmoothPixmapTransform` 会额外增加重采样成本。
- **历史库未回溯压缩**：坐标取 2 位小数只对**新写入**生效；现有库仍有大量超精度小数。
  如需瘦身要额外做一次性迁移（重写 `points`），这属改写用户数据，**未获授权前不做**。
- 缩略图/烘焙图分辨率 = 视口的**画布**分辨率（缩放 >1 时放大略软）；后续若要求极清晰，
  可把 `_apply_view` 的 scale 提到屏幕 DPR。
- 文件管理页「保存 / 另存至 / 导出图片」三个选项卡仍是占位，功能未实装。
- 后续版本号待作者决定（`v1.1.0` 已于 2026-12-06 发布）。

## 变更记录
- 2026-12-16 · **移除胶囊条右缘 10px 内收**：主程序小组件错位已修复，删除 `main.py` 的 `UI_RIGHT_INSET = 10`，
  `uiWidth` 恢复为 `max(_ui_width, 1)`（主程序总宽）；QML/遮罩/迷你缩放/右键菜单锚点均读 `uiWidth`，
  自动跟随；三种锚点下右缘 = 左缘 + 总宽。`_verify_shapes.py` [40] 改为断言“不再内收、右缘对齐”。
  六套回归全 PASS。**未提交 git**。
- 2026-12-15 · **打开右键菜单/设置页不再触发主程序“窗口进入全屏时隐藏”**：`FullScreenWindow` 在一般模式
  高度比屏幕少 6px（宽度仍满屏），使主程序 `AutoHideTask` 的 2px 容差全屏判定（前台窗口矩形盖满屏幕）
  不再命中；右键菜单定位改用父窗口尺寸，避免贴底被裁 6px；特殊模式窗口仍为真全屏。旧正式版 2.0.1.0 实机
  验证：`hide.fullscreen=true` 时打开设置页，前台为本插件窗口但 `is_window_fullscreen=False`，
  `hide.state` 保持 false、胶囊不消失。断言 `_verify_shapes_qml.py` [S8g]。**未提交 git**。
- 2026-12-15 · **一般模式设置窗口打开期间不再整窗隐藏**：胶囊隐藏时打开插件设置（含从主程序设置页打开）
  现在会先显示 `FullScreenWindow`，胶囊只保持 `opacity=0`；设置窗口开启期间反复显隐胶囊只切换透明度、
  窗口与设置页始终可见；悬停渐隐在设置窗口打开时停用（QML flags 同时排除透明输入，避免 `holdTopmost`
  重算 flags 后对话框点不到）。关闭设置后恢复贴边/迷你隐藏逻辑。
  断言：`_verify_bugfix.py` [9b] 7 条、`_verify_shapes_qml.py` [S8e/f]、[S9a/b]；并在旧正式版 2.0.1.0
  实机跑通“隐藏状态打开→反复显隐→关闭恢复隐藏”。**未提交 git**。
- 2026-12-12 · **兼容旧版主程序 2.0.1.0 正式版（其 PyInstaller 包漏打 sqlite3）**。
  旧正式版运行插件时报 `No module named 'sqlite3'`，插件根本无法加载。现在 `main.py` 先使用运行时
  自带 sqlite3，`ImportError` 时才启用 `libs/_sqlite3_fallback`（CPython 3.12.13 的 sqlite3 包 +
  `_sqlite3.pyd.bin` + `sqlite3.dll`）；因为 `cw-plugin-pack` 会忽略 `*.pyd`，扩展改名 `.pyd.bin`
  并在回退时用 `ExtensionFileLoader` 加载。新版主程序自带 sqlite3 时不会启用回退，行为不变。
  已在 2.0.1.0 实机验证插件加载、白板会话创建/恢复；六套回归断言全 PASS；模拟打包 0.23MB → 1.19MB。
  断言 `_verify_bugfix.py` [11]。**未提交 git**。
- 2026-12-08 · **新增 GitHub Issue 模板（Bug / Feature，按语言拆成 4 个单语言表单）**。
  - `bug_report_zh.yml` / `bug_report_en.yml`：只保留 3 个字段——问题描述（必填，含复现步骤/实际/期望提示）、
    环境（可选）、日志/截图（可选）；中文版全中文，English 版全英文。
  - `feature_request_zh.yml` / `feature_request_en.yml`：只保留 2 个字段——需求描述（必填）、补充/截图（可选）。
  - `.github/ISSUE_TEMPLATE/config.yml`：禁用空白 issue + 最新版下载入口。
  - **不使用 label**：靠顶层 `type: Bug` / `type: Feature`（GitHub Issue Types）自动归类；标题分别预填
    `[BUG] ` / `[Feature] `。
  GitHub Issue Forms 不支持按下拉选择隐藏字段，所以语言选择放在模板选择界面（选哪个模板就只显示哪种语言）。
  5 份 YAML 已通过 PyYAML + issue-form 结构自检（name/id 唯一、type/title 正确、无 labels）。**未提交 git**。
- 2026-12-07 · **打包/仓库清理：AGENTS/TASK_STATE 不进包；libs 不再塞 SDK 依赖**。
  ① `.github/workflows/release.yml` 的打包前删除步骤新增 `rm -f AGENTS.md TASK_STATE.md`；
  ② `pyproject.toml` 的 `dependencies` 清空（ClassWidgets SDK 由主程序提供）——之前 `cw-plugin-pack`
  会按 dependencies 把 `class-widgets-sdk` 及其依赖（pydantic/click/typing_* 等，约 8MB）装进包内
  `libs/`，且 `libs/` 会被 `sys.path.insert` 可能遮蔽主程序 SDK；
  ③ `.gitignore` 增加 `libs/ClassWidgets`、`libs/pydantic*`、`libs/click*`、`libs/bin` 等兜底规则，
  误落到仓库的打包依赖不会被提交；`libs/perfect_freehand` 仍正常跟踪。
  验证：按 CI 流程用只含 git 跟踪文件的临时目录模拟打包 → 产物不含 AGENTS/TASK_STATE/.github/previews，
  `libs/` 仅 `perfect_freehand`，包大小 3.2MB → **0.23MB**。**未提交 git**。
- 2026-12-07 · **修「快速贴边显隐后悬停渐隐失效 / 概率残留全透明可点窗口」**。
  ① **悬停渐隐失效**：`FullScreenWindow.qml` 的 `flags` 绑定统一输出 `WindowTransparentForInput`
  （之前 Python setFlag 后绑定重新求值会把这个标志清掉 → 窗口仍可点、抢焦点）；`_enable/_disable_hover_input`
  改按窗口真实 flags 重设；连接 `hoverFadeChanged → _sync_hover_fade`，并在每秒层级同步里重跑
  `_sync_hide_visibility + _sync_hover_fade` 自愈，透明度轮询/输入层不再因快速显隐丢失。
  ② **全透明但可点**：`_sync_hide_visibility` 在 hide.state=false 但窗口可见且 `opacity=0` 时重算
  `update_position()`；hide=true 时强制 `uiOpacity=0`；`_do_edge_hide` 以主程序当前 `hide.state` 为准兜底隐藏；
  显隐/悬停状态每秒同步一次。断言 [9] 新增 2 条 / [S8] 4 条。六套回归断言全 PASS；
  `main.py`（MD5 `FA1BC849CAF51E2EEA1D4BA8F3FB901C`）已同步安装副本。**未提交 git**。
- 2026-12-07 · **修 3 个显示/交互 bug**。
  ① **投影设备禁用「最大撤销步数」**：`SpecialModeSettingsPage.qml` 给撤销步数 `SettingCard` 加
  `enabled: root.isPanel`（+0.6 透明度），投影设备整卡不可操作；断言 [S6]。
  ② **置底→置顶不持久（重启才生效）**：真实 Windows 探针证明，置底窗口直接 `setFlags(Top)+SetWindowPos(TOPMOST)`
  时 `WS_EX_TOPMOST` 不生效（底层 z-order 覆盖）。`_apply_layer_flags` 改为「先清普通窗口过渡一次、再置顶」，
  并用 `_layer_applied_top/bottom` 识别 QML flags 绑定抢先写入的情况；`_sync_window_layer` 改为每秒重申图层；
  浮层期间图层变化记 pending，关闭时补应用。断言 [10]。
  ③ **贴边隐藏动画中切特殊模式 → 胶囊永久隐藏**：新增 `LessonsBackend.edgeHiding`，滑出动画期间 QML 顶栏按钮
  禁用、悬停输入层点击忽略；动画中切特殊模式会取消延迟 hide 且不隐藏主窗口；`_sync_hide_visibility` 改为与
  `hide.state` 双向对齐（隐藏态同步、解除时恢复、UI 未就绪/迷你隐藏不误 show），退出特殊模式时重算位置与
  `uiOpacity` 并在 600ms 后再对齐一次；特殊模式 uiLoader 透明度恒 1。断言 [9]/[S7]。
  六套回归断言全 PASS；安装副本 32 个文件 MD5 一致；`main.py`（MD5 `09739491D09597B9B99F3093B38C8869`）。**未提交 git**。
- 2026-12-07 · **修「再次右键胶囊后旧菜单关闭又立即重开、mask 失效、全屏右键误开菜单」**。
  根因：Qt 弹出窗在菜单外按下时已被系统关闭，主窗口只收到 release 并再次调用 `openAt`；
  同一 Menu 实例关闭/重开时 `onClosed` 可能丢失，`hideWidgetMask` 与 `showWidgetMask` 不能严格配对
  → `_mask_hide_refs` 泄漏，mask 永不恢复。
  修法（`qml/RightClickMenu.qml`）：① `lastClosedAt` 300ms 冷却，刚关闭的同一次点击不再 `openAt`；
  ② mask/置顶改为 `overlayHeld` 单实例占用 + `onVisibleChanged` 配对释放。
  断言 `_verify_shapes_qml.py` [S5] 7 条；六套回归断言全 PASS；`RightClickMenu.qml`
  （MD5 `4FD98407AF845A5478A06B3CDDA2D099`）已同步安装副本。**未提交 git**。
- 2026-12-06 · **全仓注释精简（代码零变化）**。`main.py` 注释 1390 → 540 行、文件 13052 → 11081 行；
  `qml/**` 注释 1151 → 362 行（31 个文件）。删除复述代码、历史叙事（“用户要求/原来/实测/曾尝试”）、
  ASCII 横幅、空 docstring 段落；保留接口契约、坐标/存储/撤销/多指/缓存等不变量与坑位（1~2 行）。
  校验：Python 去 docstring 后 AST 与改前一致、QML 剔注释后逐行一致；六套回归断言全 PASS；
  `_render_menu` 112 张 PNG 与基线 MD5 一致。安装副本 `main.py` + 31 个 QML 共 32 个文件 MD5 一致。
  `main.py`（MD5 `0069538391B50A74E2F28D289412A94B`）。**未提交 git**。
- 2026-12-06 · **胶囊条右缘内收 10px + 边框照搬新版主程序默认主题（双描边）**。
  ① 尺寸：`main.py` 新增 `UI_RIGHT_INSET = 10`，`LessonsBackend.uiWidth` 改为
  `max(_ui_width - 10, 1)` 的**派生值**——`_ui_width` 仍是主程序小组件总宽，`update_position`
  的 x 仍按总宽算，于是**左缘绝对位置不变、右缘左移 10px**（三种锚点都成立，含 hide 状态的滑出位置）。
  QML 侧（课程列表/按钮/遮罩/右键菜单锚点）全部读 `uiWidth`，自动跟着窄 10px。
  ② 描边：新增 `qml/CapsuleBorder.qml`，样式照搬主程序默认主题
  `ClassWidgets/Theme/components/Widget.qml` 的 `backgroundArea`——**外描边**贴外缘 1px、竖直灰渐变
  （上 `#8d8d8d@0.75` → 下 `#272727@0.40`，深浅模式相同）；**内描边**距外缘 1px、对角渐变
  （`borderBaseColor` → 透明 → `borderBaseColor`）、不透明度 ×1.2。两层都用「填色圆角矩形 +
  LinearGradient + 只留边框的圆角矩形 OpacityMask」。`qml/LessonsDisplay.qml` 用它替掉原来的单层
  1.5px 渐变边框，`borderWidth` 改为 `1 * scaleFactor`（与主程序 `BaseWidget.borderWidth = 1` 等值）。
  断言：`_verify_shapes.py` **[40] 7 条**、`_verify_shapes_qml.py` **[S4] 5 条**。六套回归全通过。
  `main.py` + `qml/LessonsDisplay.qml` + `qml/CapsuleBorder.qml` 已同步安装副本（MD5 一致）。**未提交 git**。
- 2026-12-06 · **修「主程序更新后插件设置页部分控件主题色不跟随」**。现象：设置对话框里的
  Switch / RadioButton / ComboBox / 输入框聚焦边框仍是 RinUI 内置青色 `#00CBD0`，而主程序是
  `RinConfig["theme_color"]`（当前 `#4099b2`）。
  根因（离屏对照实验证明）：RinUI 的 `Utils` / `Theme` 是**每个 QML 引擎各一份**的单例；新版主程序
  的 `RinUIWindow.load()` 会给自己的引擎 `setContextProperty("ThemeManager", RinThemeManager())`，
  RinUI 的 `Theme` 单例据此在 `Component.onCompleted` 里把 `Utils.primaryColor` 设成配置里的强调色。
  插件自建的 `QQmlApplicationEngine`（主窗口 + 特殊模式窗口）**没有这一步** →
  `typeof ThemeManager === "undefined"` → `Utils.primaryColor` 停在 `utils.qml` 的默认值 `#00CBD0`。
  修法：
  ① 新增 `_inject_rin_theme_manager(engine)`，在两个自建引擎 `engine.load` 之前注入 `ThemeManager`；
  ② `LessonsBackend` 新增 `themeAccent` 属性（`themeAccentChanged` 通知），
  1s 轮询与 `api.theme.changed` 时从 `RinConfig["theme_color"]` 同步（主程序改色只写配置、**不发信号**；
  配置未 init 时回退 `DEFAULT_CONFIG["theme_color"]`，否则 Theme 单例会把 `primaryColor` 写成
  `"transparent"`）；
  ③ `qml/SettingsDialog.qml` 加 `Binding{ target: Utils; property:"primaryColor";
  value: lessonsBackend.themeAccent; when: lessonsBackend.themeAccent !== "" }`，让已创建的窗口
  也能跟着改色（引擎单例不会跨引擎传播）。
  断言：`_verify_shapes.py` **[39] 4 条**、`_verify_shapes_qml.py` **[S3] 3 条**（含"无 ThemeManager
  → `#00CBD0`，注入后 → 配置色"的对照）。六套回归 + render 全通过。
  `main.py`（667171 B）+ `qml/SettingsDialog.qml`（13059 B）已同步安装副本，MD5 两侧一致。**未提交 git**。
- 2026-12-05 · **标定"书写速度 → 笔触粗细"曲线（原来几乎总是最粗）**。用户反馈：
  实际书写时笔触几乎永远是最粗，只有飞快地画才变细。
  根因（实测旧曲线：`p = 1 - t^0.85`，`v_slow=60 / v_fast=1800`）：
  - 300px/s 时压力 **0.83** → 线宽 0.66（最粗 0.75 的 88%）；
  - 400px/s 时 **0.77** → 0.64（85%）；
  - 要 1200px/s（飞快）才降到 0.36 → 线宽 0.43（57%）。
  真机正常书写多在 200~800px/s，因此"看不出变化"。
  修法：`_PEN_SPEED_MAP_CFG` 三档统一改为 `curve = 0.50`（≈ 1-sqrt(t)）并大幅下调
  v_fast —— soft `30/2000`、standard `20/1100`、sensitive `10/700`。
  标定后（标准档）：20px/s 压力 1.00（线宽 0.75）、100 → 0.62、200 → 0.56、400 → 0.48、
  600 → 0.41、800 → 0.36、1100+ → 0.29，即在常见书写区间就有 2 倍左右的粗细差。
  公式/下限（0.08）/EMA/起始窗口均不变，三档顺序（soft ≥ standard ≥ sensitive）保持。
  断言：`_verify_shapes.py` 新增 **[38] 7 条**（慢写最粗、300px/s 线宽 ≤75%、800px/s ≤52%、
  0~2200 严格单调、三档顺序、最细下限、**同点列只改时间戳**的端到端墨量 609→403）。
  六套回归 + render 全通过。`main.py` 已同步安装副本。**未提交 git**。
- 2026-12-05 · **多指橡皮：每指一个指示圆 + 按面积缩放 + 近邻合并成大橡皮**（用户三点）。
  ① QML 把单个 `eraserIndicator` 改成 `Repeater`（`root.eraserCircles`），多指时每个触控点
  一个圆；鼠标路径仍是 1 个（宽 32，现按屏幕 px 换算成画布单位）。
  ② 尺寸 = `max(32, 触控点直径 * 1.25)`（`ellipseDiameters`（Qt6 接触椭圆）→ `diameter` → `area` 依次取，
  上限 160）→ 接触面越大橡皮越大，**永不小于默认 32**。
  ③ `touchDrawArea` 按"与组中心距离 < 72px"贪心聚类：≥2 指的组交后端 `beginEraserCluster/
  moveEraserCluster/endEraserCluster`，位置 = 这组触控点的外接圆圆心、直径 = 恰好圈住它们；
  成员变化（合并/拆分）时旧单元关闭、新单元重建，其余只移动。
  后端：`_apply_eraser` 重构为 `_apply_erasers([...])` 的包装——一次处理多个橡皮（可不同
  宽度），只重建一次、只压一条撤销；大橡皮宽度变化时预览按"同宽连续段"拆成多笔
  （`_live_strokes()` 一并返回，由 `_redraw_active` 以 Clear 合成重画），提交时合成一次擦除。
  修复：`_apply_erasers` 的 ribbon 缓存键必须含橡皮序号（同宽的两个橡皮中心线不同，
  只按宽度缓存会复用错路径 → 第二个橡皮不生效，已用多条橡皮断言抓出）。
  接触面按 `ellipseDiameters`(Qt6 接触椭圆) → `diameter` → `area` 依次取（`_verify_shapes_qml.py` [4d] 有 40x40 → 直径 50 的断言）。\n  验证：`_verify_shapes.py` [37] 6 条、`_verify_shapes_qml.py` [4d] 13 条全 PASS；
  六套回归 + render 全通过。`main.py`（MD5 `5FDB15EA7900875902DD03A46747FA75`）/
  `qml/SpecialModeWindow.qml`（MD5 `B862F27179BF0471828C651D1FE42978`）已同步安装副本。
  **未提交 git**。
- 2026-12-05 · **圈选虚线平滑 + 笔/橡皮多指触控**（用户两项优化）。
  ① 圈选：新增 `_smooth_closed_path()`——原始鼠标路径按弧长抽稀到 ≥10px 锚点后，用与笔迹
  同一套向心 CR **环绕闭合**重采样成 ≤4px 的折线（首尾接缝也平滑）。平滑后的多边形同时用于
  命中判定与 QML 显示（新增 `selectionLassoPath` + `lassoPathChanged`，`SelectionOverlay` 的
  `lassoCanvas.points` 改为绑定它）→ 所见即所得。包围盒任一轴 <40px 的极小圈选不平滑（保持
  原判定边界，避免影响现有极小残段用例）。实测锯齿圆：最大转角 65.6° → 22.4°。
  ② 多指：QML 新增 `touchDrawArea`（`MultiPointTouchArea`，z52、`mouseEnabled:false`），
  只在笔/橡皮工具启用；每指用 `pointId` 走 `beginStrokeT/moveStrokeT/endStrokeT/cancelStrokeT`。
  后端把"进行中笔划"从单条 `_active` 推广为 `_live_strokes()`（单指 + `_touch_strokes` 按开始序号），
  `_redraw_active()` 以 `_base`（仅完成笔划）为底重画全部在画笔划；新增 `_live_begin()` /
  `_live_commit_finish()` 管理底图。压力曲线抽成 `_pressure_step()`，两指手感与单指一致。
  **撤销顺序 = 各指 `endStrokeT` 的时刻**（每指结束才 append + push 一次 add/erase）。
  切换工具时 QML 把仍在画的手指收尾（`Connections.target: lessonsBackend`），避免后端残留。
  其它工具（圈选、图形）触控区禁用 → 触摸回落为合成鼠标事件，单指行为不变。
  六套回归 + render 全通过；`main.py` / 两个 QML 已同步安装副本。**未提交 git**。
- 2026-12-05 · **修几何退化：稀疏快速笔迹在"折返采样"处的针尖/小环**。用户反馈"绘制较快、
  采样率较低时，各采样点之间出现不平滑折线"，要求排查（数据仍在安装副本 `data/`）。
  用副本 `canvas_1794844278627.db`（当前页 10 笔 105 点）逐项核对：
  ① 采样确实极稀：每笔 3~19 点，中位间距 47~177px、最长 388px；
  ② 渲染忠实于 CR：真实曲线叠在渲染结果上完全重合，各顶点切线夹角 0.000°；
  ③ 但 `长段→极短段(2.4px)→长段`（笔尖原地折返）会让极短段两侧切向量与弦**反向**，
  三次贝塞尔折回 → 实测曲率半径 **0.01px**（针尖/小环）。
  修法：`_cr_bezier()` 末尾做**反向臂修正**——臂与弦点积 < 0 时把该臂改成"沿弦 1/3"；
  凸曲线（圆/椭圆/抛物线段）臂永远与弦同向，修正永不触发（断言：控制点与未修正公式差 0）。
  实测效果：strokes 2/5 的最小曲率半径 0.01→1.89px / 0.02→11.44px，其余笔画不变。
  断言：`_verify_shapes.py` 新增 **[34] 3 条**。六套回归 + render 全通过。
  `main.py`（MD5 `88C6579C4A7E1410F6207DB45177AEA1`）已同步安装副本。**未提交 git**。
- 2026-12-05 · **绘制延迟优化（几何热路径微优化 + 活动笔划重绘节流）**——⚠️ **已从工作区回退**
  （作者把这部分连同 `_LIVE_REDRAW_INTERVAL_MS` / `set_live_redraw_interval` 一起撤掉了）。
  实证数据留档：960 点笔划的轮廓重建 5.31→4.54ms；240Hz 输入下 400 点笔划重绘 399→200 次、
  事件落后峰值 21.8→3.8ms。若将来需要重新启用，改动点是 `moveStroke` 的手绘分支 +
  `endStroke`/`cancelStroke`/`clearAll`/`load_strokes` 的 flush/cancel。
- 2026-12-05 · **笔迹连线曲线更圆润（不增加跟手延迟）**。用户反馈当前曲线“稍微有点保守”。
  根因：中心线是向心 Catmull-Rom（α=0.5）→ 三次贝塞尔，教科书 CR 在等距采样下臂长恒为
  **弦长/3**（约对应 55°~60° 弧），而书写常见弯道是 90°~120° → 曲线贴着折线走、转角偏紧。
  修法：`main.py` 新增 `_CR_ROUNDNESS = 1.3`，`_cr_bezier()` 两侧控制臂先乘该系数再钳制；
  等距臂长 ≈0.43 弦长（贴合 ~115° 弧的理想三次贝塞尔）。防打结钳制上限 `_CR_ARM_LIMIT`
  由 0.55 提到 0.70（放大后仍需钳制病态采样）：相对弦偏离上界 <0.53 弦长，仍不可能回环。
  **只放大控制臂、不增加采样点** → 离散化点数与轮廓重建耗时基本不变，不引入额外延迟。
  断言：`_verify_shapes.py` 新增 **[32] 2 条**（90° 弧中点偏离 +30% 证明更舒展；
  500px 大跳夹 4.7px 极小段最大偏离 0.311 弦长、最大转角 148.3 度，不打结）。
  六套回归全 PASS、render 差异全 0（`circle 1.049` / `hyp 1.011` 基线不变）。
  同时把绘制延迟因素量化并记入「未决问题」（活动笔划整条重建、整幅图 copy、整幅纹理重传、
  21 个属性同刷、无帧合并、MouseArea 无原生压感等）。`main.py`（MD5
  `2A7B121F3C99E035186BE3DBBCE1D69F`）已同步安装副本，两侧一致。**未提交 git**。
- 2026-10-31 · **修 bug（续）：点空白仍然不失焦——兑底区覆盖太小**。用户反馈“问题依旧”。
  用**真实鼠标点击**复现（`QTest.mouseClick` 打在对话框坐标上）确认上一版只修好了一半：
  兑底 `MouseArea` 铺在 `pageWrap`（设置页）**背后**，而设置页高度 316 < Flickable 视口 352，
  点“标题行空白”与“页面底部留白”都**收不到点击** → 焦点依旧留在输入框（实测两处 `activeFocus=True`）。
  修法：把兑底区移到 `contentItem` **最上层**并铺满（`contentItem` 改为 `Item{ ColumnLayout{...} + MouseArea }`），
  `onPressed` 里**先 `mouse.accepted = false`（不消费事件、透传给下面的控件）**再把焦点交回页面根；
  并再向外扩 `anchors.margins: -30` —— Dialog 自身有内边距（实测左右各 24），那一圈也是“点别处”。
  副作用排查（均实测通过）：点回输入框仍能拿焦点、侧边栏点项仍能切页、底部「关闭」按钮仍可按且有按下反馈、
  展开后页面仍能拖拽滚动（`contentY` 0 → 16 = 最大可滚距离）。
  断言：`_verify_shapes_qml.py` [S2] 重写为 **16 条**，全部用真实点击/真实按键（Ctrl+A 全选后键入）：
  兑底区 ≥ 内容区 + 48px；点进框得焦；键入 24 即落库；回车失焦；
  **点标题行 / 点右下角留白 / 点侧边栏空白 / 点对话框内边距 → 各自失焦并保存（26/28/31/33）**；
  重新点回框仍得焦；侧边栏切页仍生效（currentIndex → 0）；SpinBox 输入即落库、回车失焦、点空白失焦并保存（5）；
  底部「关闭」按钮 `down=True` 且能关掉对话框。
  六套回归全 PASS、`_render_menu.py` 差异全 0（`circle 1.049`/`hyp 1.011` 基线不变）。
  `qml/SettingsDialog.qml`（MD5 `CA8379707661AC76393525B41A4F162D`）已同步安装副本，
  **全部 35 个 py/qml 文件与副本 MD5 一致**。**未提交 git**。
- 2026-10-31 · **修 bug：设置页所有文本框「输入完按回车 / 点其它空白位置后焦点仍留在框里，值没保存」**。
  根因有两条：① Qt Controls 的 `TextField`/`SpinBox`/`ComboBox` **不会**在回车时自己放开焦点
  （`editingFinished` 不等于失焦），而我们的保存依赖失焦 → 值就悬在那儿；
  ② 设置页里承载内容的普通 `Item`/`Flickable` **本身不接受焦点**，点空白处**不会**把焦点从文本框抢走
  → 于是“点别处”也救不回来。
  修法：
  ① `qml/SettingsDialog.qml`：给页面容器包一层 `pageWrap`，并在页面 **背后**铺一个
  `MouseArea{ objectName:"blankFocusCatcher" }`（`anchors.fill: pageWrap`），点击即
  `pageLoader.item.forceActiveFocus()` → 等于“点空白处 = 主动交还焦点”，随后文本框失焦即保存。
  ② `qml/settings/SpecialModeSettingsPage.qml`：「最大撤销步数」下拉的 `onActivated`/`onAccepted`
  末尾补 `root.forceActiveFocus()`（回车/选中后立即失焦）；
  「下课后自动关闭」的 `SpinBox` 加 `id: delaySpin` + `Connections{ target: contentItem }`：
  `onTextEdited` 把文本即时写回 `value`（`SpinBox.value` 只在 `editingFinished` 才更新，否则
  **根本来不及落库**），`onAccepted` 补 `root.forceActiveFocus()`。
  断言：`_verify_shapes_qml.py` 新增 **[S2] 8 条**（在真实 `SettingsDialog` 里做真点击 + 真回车）：
  `blankFocusCatcher` 存在且铺满；点进文本框 `activeFocus=True`；回车 → `activeFocus=False` 且值已落库（24）；
  焦点交回页面根（= 点空白的动作）→ 失焦；展开 `SettingExpander` 后 `SpinBox` 输入即落库（45）；
  回车 → 失焦。为跑通它给 `LessonsStub` 补了 `hideWidgetMask/holdTopmost/showWidgetMask/releaseTopmost`
  四个空 `@Slot`（对话框开关会调）。
  测试踩坑记录：离屏下 `SettingExpander` 的 `content` 子项**默认不实例化**，必须 `setProperty("expanded", True)`
  且**按类名含 `"SpinBox"` 匹配**（RinUI/Qt 的 SpinBox 是 QML 类型，类名是 `SpinBox_QMLTYPE_*`，
  不是 `QQuickSpinBox`）；点击要映射到 **wrapper Window 的 `contentItem`** 再 `QTest.mouseClick`。
  六套回归全 PASS、`_render_menu.py` 无差异（`circle 1.049`/`hyp 1.011` 基线不变）。
  `qml/SettingsDialog.qml`（MD5 `A8AA1F55F1B772E143D99F9856D53910`）、
  `qml/settings/SpecialModeSettingsPage.qml`（MD5 `62AE5E0B465420276037D41E0066BEC3`）已同步安装副本，
  与源码一致。**未提交 git**。
- 2026-10-31 · **修 bug：「最大撤销步数」手动输入的数值切页后丢失**。
  根因（已用真实键入 + Loader 切页脚本复现）：控件只靠 `onActiveFocusChanged` 失焦时 commit，
  而 **Loader 卸载页面时该信号往往不触发** → 输入的值从未进设置；另外 `Component.onCompleted`
  只写 `editText` 不写 `currentIndex`，页面重建时 Qt 又把文本同步回第一项，表现为“输入的数没了”。
  修法：拆成 `applyValue(silent)` / `commit()` —— **输入即 `applyValue(true)` 落库**（不改写文本），
  回车/选下拉/失焦才 `commit()`（规范化显示）；新增 `Component.onDestruction: applyValue(true)` 兜底。
  尝试过 QML `Timer` 做 300ms 防抖，**实测在离屏/无窗口页不触发**（`editTextChanged` 正常发），故放弃。
  断言：`_verify_shapes_qml.py` [S1] 现 **15 条**（新增：键入 35 立即落库；打字中不改写文本但按 7 落库；
  明确确认后才规范化）。真实键入复现脚本结果：键入后 saved=20 → 切走 20 → 切回显示 20（idx=-1）。
  六套回归 + render 全 PASS。`qml/settings/SpecialModeSettingsPage.qml`（MD5
  `431CDF3F83A776C163D4A30B7D2382EF`）已同步安装副本。**未提交 git**。
- 2026-10-31 · **「最大撤销步数」下拉加宽 20px**（用户反馈偏窄）：`implicitWidth` 在 RinUI 默认
  `max(contentItem.implicitWidth + 50, 60)` 基础上 `+ 20`（实测 74 → **94**），三位数「100」不再拥挤。
  断言：`_verify_shapes_qml.py` [S1] 增 1 条（宽度 = 基线 + 20，容差 0.5）。六套回归 + render 全 PASS。
  `qml/settings/SpecialModeSettingsPage.qml`（MD5 `EDF4230BA7D88C811AC4CAEC437A2F46`）已同步安装副本。**未提交 git**。
- 2026-10-31 · **修 bug：切设置页再回来，「最大撤销步数」变成 50（而默认应为 30）**。
  根因：可编辑 ComboBox 的 `currentIndex` 停在默认的 **0**（= 第一项 `"50"`），而我们只写了 `editText`；
  Qt 在失焦/页面卸载/下拉重开时会把 `editText` 同步回 `textAt(currentIndex)`，接着我们的失焦 `commit()`
  就把 50 写进了设置 → 切回来看见的自然是 50。
  修法：新增 `showValue(v)` —— **先** `currentIndex = model.indexOf(String(v))`（非三档自定义值 → **-1**）
  **再**写 `editText`；`commit()` 改为“只在值与已保存不同时才 `setInt`”，空/非法输入则恢复生效值不写设置。
  断言（`_verify_shapes_qml.py` [S1] 现 **11 条**）：未写过时显示 30 且 `currentIndex == 1`；输入 50 →
  `currentIndex == 0`；输入 20 → `currentIndex == -1`；**切页重载后仍显示 20（不会跳成 50）**；
  007→7；999→100；-8→0；`abc`/空 → 不写坏且文本恢复生效值。
  验证：六套回归 + render 全 PASS。`qml/settings/SpecialModeSettingsPage.qml`（MD5
  `4601035396F4BA9496025FEF2A54E875`）已同步安装副本。**未提交 git**。
- 2026-10-31 · **`ShapeMenu.qml` 的 `chipRow.spacing` 定稿为 0**（作者确认这是设计预期，3 不是）：
  工作区源码 `spacing: 3 → 0` 并加一行说明注释，然后同步到安装副本 → **源码与副本逐文件 MD5 全部一致
  （main.py / __init__.py / 全 30 个 QML，共 32 个文件），“唯一单向例外”不再存在**。
  文档同步：`AGENTS.md §7` 的同步例外删除、`TASK_STATE` 验收命令与未决问题更新、
  `memory/index.md` 第 15/16 条改写为“已无例外文件”。
  六套回归 + render 全 PASS（胶囊行间距变化未影响任何 geometry/像素断言）。
  `qml/specialmode/ShapeMenu.qml`（MD5 `F2DC8A746F7770DC4FEC44DB987DC25C`）两侧一致。**未提交 git**。
- 2026-10-31 · **撤销步数上限（内存 + ops 表）+ 存档可撤销**。新增设置项 `undo_max_steps`
  （默认 30，0~100，0=关闭）与 `WhiteboardBackend.set_undo_limit()`（接线时、设置变更时下发，立即裁剪）；
  设置页在「笔触仿真」后新增「最大撤销步数」可编辑 ComboBox（下拉 50/30/10，可手输，夹到 0~100）。
  `ops` 表从审计日志升级为**持久化撤销栈**：`log_op` 返回行 id，`undo()` 同步 `delete_op`，
  超限 `trim_ops`，重启由 `load_ops` + `_restore_undo_from_ops()` 重建（仅栈空时，幂等）。
  断言：`_verify_memory.py` [U] **10 条**（含“存档撤销真的生效”与上限 8 重启恢复 8 步）、
  `_verify_shapes_qml.py` [S1] **8 条**（editable/三档/默认 30/007→7/999→100/-8→0/非法输入不写坏）；
  旧断言「ops 表随每次操作增长」改为新口径。六套回归 + render 全 PASS。
  真数据（1346 笔库）冒烟：ops 62 → 30，载入恢复 13 步，两次撤销 ops 30→29→28 且画面/库同步。
  `main.py`（MD5 `02E7223C67422B2EA8AEB2FFD0C5B39A`）、`qml/settings/SpecialModeSettingsPage.qml`
  （MD5 `8AEAE13C9277444EAC8AD6EB0C0EB5C4`）已同步安装副本。**未提交 git**。
- 2026-10-31 · **文档/源码一致性核查 + 安装副本回灌**：
  ① 源码与安装副本的 3 处 QML 差异里，两处属用户对副本的手改（`EraserMenu.qml`：`height 120→104`、
  `spacing 10→4`；`DataManagerPanel.qml`：`cardPadBottom 24→0`）→ 按仓库惯例**回灌到源码**，
  另一处 `ShapeMenu.qml`（`chipRow.spacing 3→0`）当时保留为文档化例外（已于同日按作者确认回写进源码）。
  ② 修正文档过期事实：`AGENTS.md §1` 的基线/`git status` 清单（原来写“工作区应保持干净”已不成立）、
  `docs/CHANGELOG-unreleased.md` 的 `main.py` 行数（12001 → **12395**）与状态行（补“f7ffc6d 之后又有未提交改动”）、
  `TASK_STATE.md` 断言数（20 → **23**）、`.github/agents/memory/design-system.md`（卡片上内边距 30→**26**、
  面板宽 ≈931→**929**）、`index.md` 新增第 14 条坐标系硬约束并重排编号。
  ③ 恢复源码缺失的 `__init__.py`（`from .main import Plugin`，仅存在于安装副本、未入库）——插件包导入必需。
  验证：六套回归全 PASS、render 无差异；回灌后源码与副本的 `main.py`/`qml/**`/`__init__.py` MD5 逐个比对仅
  `ShapeMenu.qml` 不同。**未提交 git**。
- 2026-10-31 · **UI 尺寸与缩放解耦**（关掉一条未决问题）：角度提示胶囊锚点与端点手柄命中半径
  原来直接以**画布单位**写死（`_PF_HINT_R = 28` / `16.0*16.0`），视框缩放 ≠1 时在屏幕上会等比放大/缩小。
  现改为**屏幕像素恒定**：`_pf_bisect_pt(prev, start, end, dist)` 新增 `dist` 参数，调用处传
  `_PF_HINT_R / viewScale`；`hitLineEndpoint` 用 `r = 16.0 / viewScale`（与 QML `EndHandle.hitR = 16` 对齐）。
  新增断言（`_verify_bugfix.py` [8] 共 3 条，均在缩放 = 0.9375 的非恒等映射下）：
  ① 锚点在屏幕上距角顶点 28.00px（画布 29.87）；② 锚点画布距离 = 28/缩放（误差 <0.6）；
  ③ 端点命中：屏幕偏移 15px 命中、17px 不命中。
  六套回归 + render 全 PASS（`_verify_shapes` 里原有的「锚点距顶点恒 28px」断言在缩放=1 下仍成立）。
  `main.py`（MD5 `8F1AA34615F9FDEA1366F7EEE6057A16`）已同步安装副本。
  **未提交 git**。
- 2026-10-31 · **顶点坐标落盘取 2 位小数**（承接上一轮的坐标精度讨论）。新增模块级 `_q2()` /`_q_pts()`
  （`_pat_json` 一并取整），在 `StrokeStore.add_stroke` / `insert_stroke` / `update_stroke` 三条写入路径
  统一把 **x,y 取 2 位小数**（pressure 等高精度分量不动）→ 圆/椭圆/抛物线等**曲线采样顶点**也一并收敛。
  实测真实库可省 **35%~37%** 的 `points` 文本（`canvas_1789197608230.db`：1,346 笔 2,046,009 → 1,289,773 字符）。
  **设计取舍（重要）**：取整**只在落盘层**，内存几何保持原精度——`_verify_shapes` / `_verify_solid` 里有
  抛物线「偏差 < 1e-9」等几何不变量断言，内存也取整会直接把它们打挂（第一版就试过并已回退）。
  代价：重启/切页/导入读回的点列与内存相差 ≤ 0.005 px（亚像素，不可见）。
  因此两处旧断言从「精确相等」改为「按落盘精度比较」（`_verify_shapes` 多边形读回用 `M._q2` 预期值；
  `_verify_memory` 两处 `same(..., 0.005)`）。新增断言：`_verify_bugfix.py` 先画一条直线 + 一个圆
  （130 个三角采样顶点），再直读 SQLite 校验**每个 x,y 都 ≤ 2 位小数**。
  六套回归 + render 全 PASS（`_verify_shapes_qml` 首轮因连跑时 CPU 争用报 3 条动画时序断言，
  单独重跑两次均全绿，属已知测试抖动而非回归）。`main.py`（MD5 `C3A1FED5EA77EE2FF5EB0409CD8C9E8D`）已同步安装副本。
  **未提交 git**。
- 2026-10-31 · **坐标系重构：引入视框（viewBox）映射**。`meta` 改为记「内容框」`frame_x/y/w/h`
  （= 创建时屏幕逻辑尺寸，原点 0,0，**永不修改**）+ 视口快照 `view_x/y/w/h`；**不再写 `device_pixel_ratio`**，
  缩放 = 屏幕宽 ÷ 视口宽现算。分辨率变化：新屏更宽 → 高不变、宽补足 `Δx=(x2/y2*y1-x1)/2`、原点 x −= Δx；
  更高 → 宽不变、高补足、原点 y −= Δy；宽高比不变 → 只改缩放。**实现上改为每次从内容框现算**
  （不是在上次视口上累加），因此幂等、可回退，来回换分辨率不会把内容越缩越小。
  旧库（只有 `screen_*`+DPR）按 `frame=(0,0,screen_w,screen_h)` 迁移，点列无需换算（旧点本来就是逻辑像素）。
  后端新增 `StrokeStore.get_frame/legacy_frame/set_frame/set_view`、`WhiteboardBackend._load_frame/_fit_view/
  _apply_view/_v2c/_c2v/_v2c_poly/_c2v_pairs/_c2v_flat` 与 `viewScale/viewOriginX/Y/viewFrameWidth/Height/
  viewContentWidth/Height`（notify `viewChanged`）；14 个入参槽（`beginStroke/moveStroke/beginLine/moveLine/
  beginFocusProbe/dragFocusProbe/beginSelection/updateSelection/clickSelect/applyTransform/snapScaleAspect/
  rotatedScaleTo/dragLineHandle/hitLineEndpoint`）与 8 个几何属性（`focusProbeHandles/focusProbePoint/
  figureSnapGuide/figureAngleAnchor/figureSnapHighlight/scaleAspectGuide/selectionLineHandles/selectionRect`）
  在边界处统一换算；内部互调（`beginLine→_begin_focus_probe`、`moveLine→_drag_focus_probe`、
  `rotatedScaleTo→_apply_transform`）走画布实现避免双重转换。烘焙管线 10 处 `QPainter` 注入 `_apply_view`。
  **QML 零改动**（烘焙图仍按视口尺寸产出，`Image` 仍 `anchors.fill`）。
  验证：六套回归全 PASS；`_verify_bugfix.py` 新增 [8] 20 条断言全 PASS；`_render_menu.py` 无差异
  （`circle 1.049` / `hyp 1.011` 基线不变）。`main.py`（MD5 `23945950F74FBA14AEE779CF9F361165`）已同步安装副本，两侧一致。
  **未提交 git**（由作者完成）。
- 2026-10-29 · **缩略图刷新一致性**：`addPage()` 补 `_bump_thumbs()`（与 `openHistoryPage()` / 切页 一致；
  `deletePage` 仍不 bump，由 `pageRemoved → reloadTick++` 兜底）。断言：`_dev/_verify_memory.py` **9 条**
  （加页版本递增 + `thumbsChanged` 发射 1 次 + [M3c] 7 条：基准墨迹 / 版本递增 / 缓存失效 / 墨量增长 /
  导入后版本递增 / 导入后缓存清空 / 导入内容一致）；`_dev/_verify_shapes_qml.py` **6 条**
  （`:2460` URL 通道、`:2464` `&v=7&`+`&o=`、`:2468` `cache=false`、`:2478` 历史 URL 通道、`:2485` `&v=<mtime>`、
  `:2500` `thumbsChanged.emit()` → 7 个 URL 的 `&o=` 全变）。
  同时**纠正上轮误报**：`DataManagerPanel.qml:533-535` / `:577-579` 的缩略图 URL 一直带 `&v=`/`&o=`
  （跨行拼接，单行 grep 误判）；已改 `memory/index.md` 第 12 条与 `AGENTS.md §2`（`libs/` 实为**已跟踪**，非 gitignored）。
  六套回归 + render 全 PASS；`main.py`（MD5 `925DD8B162E1082745FEFE6E0E2AE69D`）与
  `qml/specialmode/PageListMenu.qml`（MD5 `4010F2816C5A06D45818F646ADD95EF8`）已同步安装副本，两侧一致。
  未提交 git（由作者完成）；`libs/perfect_freehand/` 早已在 `f7ffc6d` 入库，无需再提交。
- 2026-10-28 · Agent 工作流验收 + 文档漂移修正：`AGENTS.md §1`（基线改为「tag v1.1.0-alpha + 后续已提交 f7ffc6d，工作区应干净」）、
  `AGENTS.md §5`（`_tf_*`/`_ax_*` 是状态字段而非方法前缀，改为点名真实入口 + 行号收窄到 3744-3748 / 3768-3771）、
  `AGENTS.md §2/§3`（`docs/` 标注 gitignored；补 UTF-8 控制台前置步骤；补墨量比已知基线 `circle 1.049` / `hyp 1.011`）、
  `.github/agents/memory/index.md` 补 3 条后端硬约束（命名 / `v=` 只用于破缓存 + 两处现存违例 / `pages.json` 非原子写与删页不可撤销）、
  `docs/CHANGELOG-unreleased.md` 状态行改「已提交未发版」+ 给「建议的提交拆分」加过期说明 + 追加文档修正留痕。
  **未改任何代码**；compile=0，六套回归 + render 全 PASS（结果见上）；Reviewer 第 1 次派发因模型侧 502 失败、重派后放行，
  5 条建议项已全部采纳。未同步安装副本（无 `main.py`/`qml` 变更）。
- 2026-10-28 · 工作流文档落地（`AGENTS.md` 补全目录/命令/QML 与后端约定/同步副本/收尾清单；
  `TASK_STATE.md` 补仓库口径的风险分级与验收命令；`releaser.agent.md` 按新版规范重写；
  `orchestrator.agent.md` 修正工具名并加"收尾三件套/不提交 git"；新增 `.github/agents/memory/{index,design-system}.md`
  与 `docs/CHANGELOG-unreleased.md`）· 未改代码，六套回归 + render 全 PASS。
- 2026-10-28 · `docs/CHANGELOG-unreleased.md` 扩写：补上更早期改动（换课按钮、悬停渐隐、迷你模式适配、
  平板适配、主程序设置页入口、新增设置项、预备时段高亮修复），并按"不写像素/参数微调、不单列新功能的后续修补"
  的口径重排；基线核对到 `v1.1.0-alpha`（`main.py` 3021 → 12001 行）。

