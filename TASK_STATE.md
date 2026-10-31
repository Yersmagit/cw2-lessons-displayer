# Task State

> **本文件是 Agent 工作流的一部分，不是可选的草稿**：
> 任务开始（定契约前）由主 Agent 填「基本信息 / 接口契约 / 文件所有权 / 验收命令」；
> 实现与自测后填「测试结果 / 截图路径」；Reviewer 回填「Reviewer 结论」；
> 收尾时写「变更记录 / 未决问题」。**每轮任务结束必须更新，不要留空占位。**
>
> 字段说明与仓库约定见 `AGENTS.md`；前端 token 见 `.github/agents/memory/design-system.md`。

## 基本信息
- 任务类型: `feature`（撤销栈步数上限 + 存档可撤销）
- 风险等级: **high**（动 `main.py` 存储层 `ops` 语义与撤销链路 + 插件设置项 + 设置页 QML）
- 目标: ① 手写板设置页在「笔触仿真」之后新增「最大撤销步数」（可编辑 ComboBox：50/30/10，
  可输 0~100，默认 30）；② 该上限对**内存撤销栈**与**持久化 `ops` 表**同时生效；
  ③ 让存到硬盘上的画板也能撤销（从 `ops` 表重建撤销栈）。


**风险等级判定（本仓库口径）**
- `low`：纯文案、单个 QML 常量微调、`_dev/` 测试脚本改动。
- `medium`：单个 QML 组件布局/配色/动画；不触碰 `_tf_*` / `_ax_*` / `_pf_*` 的后端小改。
- `high`：`main.py` 里的图形/坐标系/多页/存储路径；`main.py` 与 QML 的接口（`@Property`/`@Slot`）；
  文件管理页这类会读写用户数据的模块。

## 接口契约
- **新设置项**：`undo_max_steps`（int，默认 **30**，范围 0~100；0 = 关闭撤销）。
- **新 `@Slot`**：`WhiteboardBackend.set_undo_limit(int)`——接线时与设置变更时下发，立即生效。
- **`StrokeStore` 新增/变更**：`log_op()` 现在**返回行 id**；新增 `trim_ops(max_rows)` /
  `load_ops(limit)` / `delete_op(op_id)` / `count_ops()`。`ops` 表语义从“只写不读的审计日志”
  改为**持久化撤销栈**（撤销删行、超限裁老行、重启回读重建）。
- **不变**：QML 仍只靠 `whiteboardBackend.undo()` / `canUndo` 交互；设置页仅读写 `settingsBackend.getInt/setInt`。

## 文件所有权
| 文件/目录 | 主责Agent | 状态 |
|---|---|---|
| `main.py`（`StrokeStore` ops API + 撤销上限/恢复 + 设置默认值与下发） | Orchestrator | 完成 |
| `qml/settings/SpecialModeSettingsPage.qml`（新增「最大撤销步数」可编辑下拉） | Orchestrator | 完成 |
| `_dev/_verify_memory.py`（新增 [U] 10 条断言 + 修正 1 条旧断言口径） | Orchestrator | 完成 |
| `_dev/_verify_shapes_qml.py`（新增 [S1] 8 条设置页断言 + 扩展 SettingsStub） | Orchestrator | 完成 |
| `AGENTS.md` / `.github/agents/memory/*` / `docs/CHANGELOG-unreleased.md` / `TASK_STATE.md` | Orchestrator | 完成 |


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
  - 现状：撤销栈是**纯内存**（`_undo_stack`，每页一份）；`ops` 表虽然一直在写，但**全文件 `FROM ops` 外 0 处读取**
    → 重启后 `canUndo` 永远为 False，存档数据“不可撤销”。
  - 两道现有上限：`_UNDO_MAX_OPS = 400`（条）与 `_UNDO_BUDGET_BYTES = 24MB`（单页字节预算）；
    新设置只作用于**条数**（再加一个 400 的硬顶，防止手改 settings 绕过），字节预算保留。
  - 关键设计：ops 表若不随撤销删除，重启后会把“已撤销的操作”又当成可撤销 → 必须 `undo()` 时同步删行
    （`_drop_undo_row`，用 `_op_file` 避开“清屏链跨文件时 id 撞车”）。
  - 上限设为 0 时**不写 ops**（否则日志无上限地长得比上限更快）。
  - 恢复点在 `load_strokes` / `_switch_to_page` / `deletePage` / `addPage` 之后的 `_fit_view()` 旁
    （`_restore_undo_from_ops()`，仅当内存栈为空时重建，因此幂等）。
  - RinUI 的 `ComboBox` 就是 Qt Controls 的薄封装，`editable: true` + `editText` + `validator` 可用；
    ⚠️ Qt 只在 `currentIndex` **变化**时把 `editText` 同步成该项文本（初始就是 0 → 首项不会刷新）。
- 关键文件/行号: `main.py` `StrokeStore.log_op/trim_ops/load_ops/delete_op/count_ops`、
  `WhiteboardBackend._push_undo/set_undo_limit/_drop_undo_row/_restore_undo_from_ops/_trim_undo_stack/undo`、
  `DEFAULT_SETTINGS["undo_max_steps"]`、`_on_plugin_settings_changed`、`_prepare_special_window`（接线点）
- 基线: HEAD `dfd176a`（2026-10-31「fix: 调整屏幕分辨率时画板适应屏幕」，已推送）；
  本轮改动在该提交之上、尚未提交

## 测试结果
- 命令: `python -m py_compile main.py` + 六套 `_dev/_verify_*.py` + `_dev/_render_menu.py`
- 结果: compile=0；六套全部「FAILED: 无 —— 全部通过」；render 无任何差异项（`circle 1.049` / `hyp 1.011` 基线不变）
- 新增/修正断言（全部 PASS）:
  - `_dev/_verify_memory.py` **[U] 10 条**：默认上限 30；画 35 笔后内存栈裁到 30、ops 也是 30；
    撤销一步 → 笔迹 −1 且 ops 行 −1；上限改 10 → 两边立即裁到 10；超范围夹到 100 / 0；
    上限 0 → 栈空 + ops 空 + `canUndo` False；恢复上限后继续记 5 步；
    重开存档后撤销栈从 ops 恢复 5 步；**存档撤销真的生效**（最后一笔从内存与 DB 同时消失，ops 减到 4）；
    上限 8 时重启 → 恢复 8 步。旧断言「ops 表随每次操作增长」改为
    「ops 与内存栈同步（操作 +1、撤销 −1）」+「新画一笔 +1、撤销后回退」。
  - `_dev/_verify_shapes_qml.py` **[S1] 8 条**：设置页加载出可编辑下拉（editable、count=3）；三档 = 50/30/10；
    初始显示默认 30；选 50 → 写入设置；`007` → 7；`999` → 100；`-8` → 0；`abc` → 不写坏设置。
- 真数据冒烟（`canvas_1789197608230.db` 副本，1346 笔）：原有 ops 62 行 → 裁到 30；载入后
  恢复 13 步（字节预算再裁一次，预期）；连续两次撤销：ops 30→29→28，笔迹数与库内容同步变化。
- 时间: 2026-10-31


## 截图路径（前端）
- 本轮 QML 改动仅 `ShapeMenu.qml` 的 `chipRow.spacing: 3 → 0` 与设置页新增一行；未单独截图
  （间距变化已由 QML 套件的胶囊/指示条几何断言覆盖；如需目视可跑 `DM_SHOT=1`）
- 面板/弹层: 沿用上一轮 `_dev/_dev_out/datamanager*.png`

## Reviewer 结论
- 状态: **待审**（本轮由 Orchestrator 自测完毕，尚未派发 Reviewer）
- 轮次: 0
- 阻断项: 待填
- 放行条件: 待填。自测已确认：六套回归全 PASS、render 无差异、[U] 10 + [S1] 8 条新断言全 PASS

## 未决问题
- 本轮新增：**历史库未回溯压缩**——取 2 位小数只对**新写入**生效；现有库里仍有大量超精度小数
  （实测 `canvas_1789188905382.db` 1,476 个、`canvas_1789197608230.db` 67,976 个坐标超 2 位）。
  如需瘦身要额外做一次性迁移（重写 `points`），这属改写用户数据，**未获授权前不做**。
- 本轮新增：`figureAngleAnchor` 的「角平分线 28px」与 `hitLineEndpoint` 的「16px 命中半径」仍是**画布单位**
  （缩放 ≠1 时屏幕上会等比放大/缩小）→ 若要求 UI 尺寸恒定，需改成除以 `viewScale`。
- 本轮新增：缩略图/烘焙图分辨率 = 视口的**画布**分辨率（缩放 >1 时放大略软）；后续若要求极清晰，
  可把 `_apply_view` 的 scale 提到屏幕 DPR。
- ✅ 已解决（2026-10-31）：`figureAngleAnchor` 的 28px 与 `hitLineEndpoint` 的 16px 已改为**屏幕像素恒定**
  （画布单位 = `28 / viewScale`、`16 / viewScale`）。新增 3 条断言锁死（`_verify_bugfix.py` [8]）。
- 文件管理页「保存 / 另存至 / 导出图片」三个选项卡仍是占位，功能未实装。
- ✅ 已解决（2026-10-31）：`ShapeMenu.qml` 的 `chipRow.spacing` 经作者确认为 **0 才是设计预期**，
  已把工作区源码也改成 0 → 源码与安装副本字节一致，**不再有“单向例外”文件**，同步恢复为直接覆盖。
- `v1.1.0-alpha` 之后的改动已提交（`f7ffc6d`）但未打 tag；下一版号（`1.1.1` 还是 `1.2.0`）待作者决定。

## 变更记录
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

