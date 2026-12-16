# AGENTS.md

> 本仓库（`cw2-lessons-displayer`：Class Widgets 2 插件「LessonBoard 课程灵动条 & 手写板」）里
> AI Agent 的**唯一入口文档**。任务开始先读；仓库事实有变化时**必须**同步更新本文件。
>
> 相关文件：任务账本 `TASK_STATE.md`、长期记忆 `.github/agents/memory/index.md`、
> 未发布改动日志 `docs/CHANGELOG-unreleased.md`、主 Agent `.github/agents/orchestrator.agent.md`。

## 1. 这是什么项目

- 形态：Class Widgets 2 的插件（`cwplugin.json` 里的 `id = com.yersmagit.lessonsdisplayer`）。
- 组成：**后端一个文件** `main.py`（PySide6 + QML 桥接、手写笔迹存储与烘焙）+ **前端** `qml/`。
- 能力：课程表灵动条（`LessonsDisplay.qml`）、全屏手写板（特殊模式：白板/黑板、笔/橡皮/选择/直线/形状/坐标系、多页、文件管理）。
- 版本：`cwplugin.json.version` 与 `pyproject.toml [project].version` **两处必须一致**。
- 当前基线：**tag `v1.1.2`（2026-12-12 发布，提交 `ad5c1fe`）**。
  当前工作区（未提交）是本轮修复：一般模式设置窗口打开期间保持全屏窗口显示——胶囊隐藏时只把胶囊透明度
  调到 0、不整窗 `hide()`；胶囊隐藏时从主程序设置页打开插件设置也能正常显示；设置开启期间反复显隐胶囊
  只切换透明度；悬停渐隐/透明输入让路设置窗口（`main.py` 的 `_settings_dialog_open` 状态机 +
  `qml/SettingsDialog.qml` + `qml/FullScreenWindow.qml`）；并且一般模式窗口高度比屏幕少 6px，
  躲过主程序 `AutoHideTask` 的 2px 容差全屏判定，避免打开右键菜单/设置页触发“窗口进入全屏时隐藏”；
  以及移除胶囊条右缘 10px 内收（主程序小组件错位已修复，`uiWidth` 恢复为主程序总宽）。
  改动由仓库作者自行提交，Agent 不执行 commit/push/tag（用户明确要求发版时除外，见 §9）。
  `docs/CHANGELOG-unreleased.md` 是「`v1.1.0-alpha` → 现在」全部未发布改动的可读摘要。

## 2. 目录职责

| 路径 | 职责 | 备注 |
|---|---|---|
| `main.py` | 后端全部逻辑（`WhiteboardBackend` / `LessonsBackend` / `StrokeStore` / `WhiteboardImageProvider`） | 单文件巨型文件，改前先 grep 定位 |
| `qml/LessonsDisplay.qml` | 灵动条主界面 | 用 `lessonsBackend.scaleFactor` 缩放 |
| `qml/CapsuleBorder.qml` | 胶囊双描边组件（外 1px 灰渐变 + 内 1px 对角亮渐变） | 样式照搬主程序默认主题 `Widget.qml`；改样式两边一起对 |
| `qml/SpecialModeWindow.qml` | 手写板窗口/画布/弹层调度 | 手写板所有弹层都挂这里 |
| `qml/specialmode/` | 手写板部件（工具栏、各类菜单、选中态、提示、预览） | 尺寸固定 px，不乘 scaleFactor |
| `qml/specialmode/datamanager/` | 文件管理页（`DataManagerOverlay` → `DataManagerPanel` → `PageTile`） | Loader 按需加载，关闭即销毁 |
| `qml/settings/` | 设置页 | — |
| `previews/`、`icon.png` | 预览图与插件图标 | — |
| `_research_extract/` | 反编译参考（主程序内部实现） | **只读参考，不要打包/引用** |
| `_dev/` | 本机开发工具：六套 offscreen 测试、像素渲染比对、桩模块 | **gitignored，不进安装副本** |
| `libs/perfect_freehand/` | vendored 依赖（手写笔迹仿真）：`main.py` 里 `sys.path.insert(..., "libs")` + `from perfect_freehand import get_stroke`，失败回退 `_HAS_PERFECT_FREEHAND=False` | **已入库跟踪**（`f7ffc6d` 加入），许可见同目录 `PERFECT_FREEHAND_LICENSE.txt`；`pyproject.toml` 的 `dependencies` 只放**第三方且需要随包分发**的库，**ClassWidgets SDK 由主程序提供、不要写进去**（否则 `cw-plugin-pack` 会把 SDK/pydantic/click 等装进包内 `libs/`，约 8MB 且可能遮蔽主程序 SDK） |
| `libs/_sqlite3_fallback/` | 旧正式版主程序（2.0.1.0）PyInstaller 包漏打 sqlite3 时的回退副本 | CPython 3.12.13 的 `sqlite3` 包 + `_sqlite3.pyd.bin` + `sqlite3.dll` + `PYTHON_LICENSE.txt`。**扩展名必须是 `.pyd.bin`**：`cw-plugin-pack` 默认忽略 `*.pyd`；`main.py` 用 `ExtensionFileLoader` 加载。新版主程序有 sqlite3 时不会启用 |
| `RinUI/`、`.venv*/`、`__pycache__/`、`log/` | 依赖/运行产物 | gitignored |
| `.github/agents/` | Agent 说明与长期记忆 | 见 §8 |
| `.github/ISSUE_TEMPLATE/` | GitHub Issue 表单：Bug/Feature × 中文/English 共 4 个单语言模板 | 只改表单文案/字段；`config.yml` 关空白 issue；**不用 labels，靠顶层 `type: Bug/Feature` 自动归类** |
| `docs/` | 未发布改动日志 | **gitignored**（本地留痕，不入库；`.gitignore` 显式忽略 `docs/CHANGELOG-unreleased.md`） |

## 3. 环境与命令

- **运行/测试用主程序 venv**：`C:\Users\32852\Desktop\文件\Class-Widgets-2\.venv\Scripts\python.exe`
  （仓库里的 `.venv-1` / `.venv-2` 只用于局部试验，别当默认解释器）。
- **安装副本**（在真实主程序里验证用）：`C:\Users\32852\Desktop\文件\Class-Widgets-2\plugins\com.yersmagit.lessonsdisplayer\`。
- **旧版主程序**（兼容性验证）：`C:\Class Widgets\Class_Widgets_2.0.1.0\`（最新正式版）。实测 2.0.1.0 与
  2.0.0.0 的 PyInstaller 包**都没有 sqlite3**（主程序自身不 import 它，PyInstaller 不会自动收集）；
  插件必须走 `libs/_sqlite3_fallback`。验证方式：把 `main.py` + `libs/_sqlite3_fallback` 覆盖到它的
  `plugins\com.yersmagit.lessonsdisplayer\`，启动 `Class Widgets 2.exe` 后看 `logs\` 与插件日志是否加载成功。
- 语法检查：`python -m py_compile main.py`
- **先切 UTF-8 控制台**（Python 输出 UTF-8，而控制台默认 936 → 中文 PASS/FAILED 行会乱码，
  看起来像测试挂了）：

  ```powershell
  [Console]::OutputEncoding = [System.Text.Encoding]::UTF8
  $env:PYTHONIOENCODING = 'utf-8'
  ```

- **六套离屏回归**（全部在 offscreen 下跑，缺一不可）：

  ```powershell
  $py = 'C:\Users\32852\Desktop\文件\Class-Widgets-2\.venv\Scripts\python.exe'
  foreach ($s in '_verify_shapes','_verify_shapes_qml','_verify_bugfix','_verify_fix3','_verify_memory','_verify_solid') {
      & $py -u "_dev\$s.py" *> "_dev\_dev_out\$s.log"
      (Get-Content "_dev\_dev_out\$s.log" -Encoding Unicode | Select-String 'FAILED:' | Select-Object -Last 1).Line
  }
  ```

- **像素一致性**（形状/立体/坐标系小图标 QML↔Python）：`& $py -u _dev\_render_menu.py`
  → 关注「差异采样点: 0」与墨量比 ≈1.000。已知基线例外：`circle ≈1.049`、`hyp ≈1.011`
  （`shapes` 那批的曲线近似），其余 1.000~1.005；出现新的大偏差（如 1.11）才是"少画/多画"。
- **截图**：设环境变量 `DM_SHOT=1` 跑 `_dev\_verify_shapes_qml.py`，会输出
  `_dev\_dev_out\datamanager.png` / `datamanager_panel.png`（2× 的 `datamanager_zoom.png`）。
- 没有本地构建命令：`.cwplugin` / `.zip` 由 CI（`.github/workflows/release.yml`）在打 tag 时生成。

## 4. 前端约定（QML）

1. **尺寸一律用整数**（坐标/宽高/字号/圆角）；派生几何用 `Math.round` / `Math.floor` 并声明成 `int`。
   圆角需要 `w/2` 时写整数（如 3 宽胶囊写 `radius: 2`，Qt 会自动夹成胶囊）。
2. **图标只用 RinUI `Icon`**：
   - 名字必须能在 `.venv\Lib\site-packages\RinUI\assets\fonts\FluentSystemIcons-Index.js` 里搜到，**只认 `*_20_regular` / `*_20_filled`**；
   - `size ≈ 设计稿 Segoe 字号 × 1.25`（详见 `.github/agents/memory/design-system.md`）；
   - 不要给 `Icon` 设 `width/height`，不要改 `font.family`，颜色只用 `color:`；
   - 名字写错**不会报错**，只会渲染空白。
3. **文字**：需要精确字号/颜色时用 `import QtQuick 2.15 as QQ` + `QQ.Text`；
   `import RinUI` 后的裸 `Text` 是 RinUI 包装件（自带主题色/固定行高），会覆盖自定义配色。
4. **配色跟随模式**：`lessonsBackend.mode === "whiteboard"` → 亮色，否则暗色；
   所有颜色从 `lightMode` 派生（如 `fg = lightMode ? "#000000" : "#FFFFFF"`），不要写死。
5. **弹层生命周期**：重资源（缩略图等）用 `Loader` + `source: open ? "..." : ""`，关闭即销毁；
   关闭时同时清后端缓存（如 `clearDataManagerCache()`）。
6. **不要在高频回调里 new 对象**：画布重绘走 `_redraw_active()`，预览几何现算不落盘。
7. **多指触控只用于笔/橡皮**：`SpecialModeWindow` 里 `touchDrawArea`（`MultiPointTouchArea`，
   `mouseEnabled: false`）只在 `activeTool ∈ {1,2}` 且窗口可见时启用，每指用 `pointId` 独立通道
   （`beginStrokeT/moveStrokeT/endStrokeT/cancelStrokeT`）。**其它工具（圈选、图形）保持单指**——
   它们依赖 `MouseArea` 的合成鼠标事件；触控区在这些工具下禁用，触摸才会回落成鼠标事件。
   新增/修改触控逻辑后要跑 `_verify_shapes_qml.py` 的 `[4b]` 与 `_verify_shapes.py` 的 `[36]`。
8. **橡皮指示圆可以有多个**：`root.eraserCircles`（`Repeater` 渲染）由 `touchDrawArea.unitCircles`
   + 鼠标位置派生。尺寸 = `max(eraserBaseSize(32), 触控点直径 * 1.25)`（上限 160；直径取 `ellipseDiameters` / `diameter` / `area`），
   **不得小于默认 32**；多个触控点中心距 < `eraserMergeDist(72)` 时合并成**一个**大橡皮
   （外接圆，恰好圈住这些触控点），并由后端 `beginEraserCluster/moveEraserCluster/endEraserCluster`
   走"一个大橡皮"擦除（一次提交、一条撤销）；分开后自动恢复多个。改这里要跑
   `_verify_shapes_qml.py` 的 `[4d]` 与 `_verify_shapes.py` 的 `[37]`。
9. **圈选虚线路径来自后端**：`SelectionOverlay` 的 `lassoCanvas.points` 绑定
   `whiteboardBackend.selectionLassoPath`（已平滑、视口坐标），**不要再在 QML 里用原始鼠标点**——
   判定与显示必须同一条曲线。
7. **可编辑控件必须“回车/点空白就失焦并保存”**（Qt Controls 默认做不到）：
   - 控件 `onAccepted` / `onActivated` 末尾 `root.forceActiveFocus()`（回车不会自动放开焦点）；
   - **点空白处**：在 `contentItem` 最上层放一个 `MouseArea{ objectName:"blankFocusCatcher"; anchors.fill: parent }`，
     `onPressed` 里先 `mouse.accepted = false` **（不消费事件、透传给下面的控件）** 再把焦点交回页面根：
     `if (pageLoader.item) pageLoader.item.forceActiveFocus()`。
     必须铺满整个内容区——只在某个子容器背后铺时，点标题栏/阴影/滚动留白都收不到；
   - `SpinBox.value` 只在 `editingFinished` 更新 → 要“输入即保存”必须
     `Connections{ target: contentItem; function onTextEdited(){...} }` 手动回写；`ComboBox` 见记忆第 18 条。
   - 断言必须用**真实鼠标点击/真实按键**（`QTest.mouseClick` + `QKeyEvent`），直接调
     `forceActiveFocus()` 只能验证“机制”不能验证“点得到”。在 `_dev/_verify_shapes_qml.py` [S2]。
10. **强调色（主题色）跟随主程序**：RinUI 的 `Utils` / `Theme` 是**每个 QML 引擎各一份**的单例，
   插件自建 `QQmlApplicationEngine` 必须
   ① 在建引擎时 `_inject_rin_theme_manager(engine)`（`engine.load` 之前；缺了这步 RinUI 的
   `Theme` 单例拿不到主程序强调色，`Utils.primaryColor` 停在 RinUI 内置 `#00CBD0`）；
   ② 在用强调色的窗口里 `Binding{ target: Utils; property:"primaryColor";
   value: lessonsBackend.themeAccent; when: lessonsBackend.themeAccent !== "" }`
   （主程序改色不会自动传播到别的引擎）。当前绑定在 `qml/SettingsDialog.qml`（Switch /
   RadioButton / ComboBox / 输入框聚焦边框都吃 `Utils.primaryColor`）。
   后端 `LessonsBackend.themeAccent` 由 1s 轮询 `RinConfig["theme_color"]` 推送（主程序设置页
   改色只写配置、不发信号）。断言 `_verify_shapes.py` [39] / `_verify_shapes_qml.py` [S3]。
11. **胶囊条尺寸/描边**：
   - 宽度 = 主程序小组件总宽（`uiWidth = max(_ui_width, 1)`），**x 也按总宽算** → 左右缘与主程序小组件对齐。
     历史上为绕开主程序错位曾右缘内收 10px（`UI_RIGHT_INSET`），主程序修复后已于 2026-12-16 移除；
     勿再引入右缘内收。断言 `_verify_shapes.py` [40]。
   - 描边走 `qml/CapsuleBorder.qml`（外 1px 竖直灰渐变 `#8d8d8d@0.75→#272727@0.40` +
     内 1px 对角 `borderBaseColor→透明→borderBaseColor`、不透明度 ×1.2），与主程序默认主题
     `ClassWidgets/Theme/components/Widget.qml` 一致；`borderWidth = 1 * scaleFactor`。
     断言 `_verify_shapes.py` [40] / `_verify_shapes_qml.py` [S4]。
   ⚠️ 描边里任何 `anchors.margins` / `radius` 若算出 **NaN**（测试桩没给 `scaleFactor` /
     `widgetRadius` / `bgOpacity` 时就会），Qt Quick 布局会**死循环**（CPU 100%、窗口 show 后卡住）
     —— `_verify_shapes_qml.py` 的 `LessonsStub` 必须提供这三个真实值。

12. **设置窗口与整窗显隐**：`SettingsDialog.openDialog()` 必须先调 `lessonsBackend.settingsDialogOpened()`，
    `onClosed` 在 `showWidgetMask/releaseTopmost` 后调 `settingsDialogClosed()`；后端据此维护
    `Plugin._settings_dialog_open`。设置窗口打开期间（一般模式）`FullScreenWindow` 禁止 `window.hide()`：
    胶囊隐藏只把 `backend._opacity` 置 0；贴边/迷你隐藏定时器要停掉；关闭后恢复原逻辑。
    `openSettingsDialog()` 在排队 `openDialog` 前先 show 主窗口（覆盖胶囊已隐藏时从主程序设置页打开）。
    悬停渐隐在设置打开时必须停用，且 `FullScreenWindow` 的 flags 绑定要写成
    `hoverFade && !settingsDialogOpen`（否则 `holdTopmost` 触发绑定重算会重新加上透明输入）。
    改显隐逻辑后必跑 `_verify_bugfix.py` [9b] 与 `_verify_shapes_qml.py` [S8e/f]、[S9a/b]。

13. **躲主程序“窗口进入全屏时隐藏”**：主程序 `AutoHideTask` 用前台窗口矩形与主屏四边容差 2px 判全屏
    （`is_window_fullscreen`；新版还会记住被判定过的 hwnd）。插件一般模式窗口是整屏透明浮层，打开右键菜单/
    设置页时会成为前台窗口 → 被误判全屏 → 主程序把 `hide.state` 置 true 自动隐藏胶囊。
    **勿去掉** `FullScreenWindow.autoHideGuardInset`（normal=6）：一般模式 `height = Screen.height - 6`，
    宽度与 (0,0) 不变，从而 `rect` 不满足“盖满屏幕”；特殊模式 inset=0 保持真全屏。右键菜单边界钳制须用
    父窗口实际尺寸（`RightClickMenu.qml`），否则贴底菜单会被裁 6px。改这里跑 `_verify_shapes_qml.py` [S8g]，
    并用旧正式版 `hide.fullscreen=true` 实机验证 `hide.state` 保持 false。若主程序以后修改全屏判定容差/规则，
    需要同步复核这个 6px。

## 5. 后端约定（`main.py`）

- QML 要调用的方法**必须是 `@Slot(...)`**（`@Property` 用 `notify=` 绑定信号），否则 QML 里调用会静默失败。
- 笔迹模型：每条 stroke = `{op, color, width, points, style, pat, grp, seq}`；
  `style` 为空 = 手绘，`"arrow"` = 线型，`fig:<kind>` = 图形，`grp` 把多笔图形成组（整组选中/一次撤销）。
- **笔迹曲线（中心线）**：向心 Catmull-Rom（`_CR_ALPHA=0.5`）→ 三次贝塞尔，逐段精确穿过采样点；
  控制臂先乘 `_CR_ROUNDNESS`（1.3，等距臂长 ≈0.43 弦长 ≈ 115° 弧的理想贝塞尔）再按
  `_CR_ARM_LIMIT`（0.70）钳制，最后做**反向臂修正**（臂与弦点积 < 0 → 改成沿弦 1/3；
  "长段夹极短段"的折返采样会让切向量与弦反向、贝塞尔折回成针尖/小环，实测曲率半径 0.01px）。
  凸曲线永远不触发该修正。放大臂长只为弯道更圆润（**不增加采样点/延迟**），钳制是防打结兜底。
  `_cr_segments` 按 `_CURVE_TOL=0.25px` 自适应细分；`_stroke_path`（回退/橡皮/选择）与
  `_stroke_dense_points_p`（喂 perfect-freehand）共用同一构造，改常数会影响所有笔迹渲染。
- **速度→粗细（笔触仿真）**：`p = 1 - t^curve`，`t = clamp((v - v_slow)/(v_fast - v_slow))`；
  三档 `curve` 统一 **0.50**（≈1-sqrt(t)），`v_slow/v_fast`：soft `30/2000`、standard `20/1100`、
  sensitive `10/700`；线宽 = `width*(0.25 + 0.5p)`。
  ⚠️ 旧值（standard `60/1800/0.85`）在 300~400px/s 压力仍有 0.77~0.83（线宽 ≈最粗的 85%~88%）→
  用户反馈"笔触永远最粗、只有飞快画才变细"。标定后标准档线宽：20px/s 0.75（最粗）、
  200 → 0.56、400 → 0.48、800 → 0.36、1100+ → 0.29（最细）。改这里后跑 `_verify_shapes.py` [38]。
- **进行中的笔划 = 单指 `_active` + 多指 `_touch_strokes`**：`_live_strokes()` 按开始序号返回
  全部在画的笔划，`_redraw_active()` 以 `_base`（仅含已完成笔划的快照）为底把它们全部重画。
  `_live_begin()` 只在没有在画笔划时拍快照；`_live_commit_finish()` 在一笔提交后重建底图并
  补画其余在画笔划（最后一笔结束则清空 `_base`）。
  多指走 `beginStrokeT/moveStrokeT/endStrokeT/cancelStrokeT(pid,...)`，每指独立的速度/压力状态
  （`_pressure_step()` 与单指共用）；**撤销按各指 `endStrokeT` 的时刻入栈**（= 结束顺序，后进先出）。
  改这条链路后跑 `_verify_shapes.py` [36]。
- **圈选路径平滑**：`_smooth_closed_path()`（抽稀 ≥10px → 向心 CR 环绕闭合重采样 ≤4px）用于
  `beginSelection/updateSelection`；平滑后的多边形既做命中判定（`_select_inside_polygon`）
  又通过 `selectionLassoPath` 给 QML 画虚线 → 所见即所得。包围盒任一轴 <40px 时不平滑（极小圈选
  判定边界保持原样）。改这条链路后跑 `_verify_shapes.py` [35]。
- **擦除（可多路合并）**：`_apply_eraser(stroke)` 是 `_apply_erasers([...])` 的单元素特例；
  后者一次处理**多个**橡皮路径（可以是不同宽度），只重建一次、只压一条撤销。
  QML 把靠得近（中心距 <72px）的橡皮手指交 `beginEraserCluster(cid, width, x, y)` /
  `moveEraserCluster` / `endEraserCluster`，后端把宽度变化按"同宽连续段"拆成多条预览笔划
  （`_live_strokes()` 一并返回，按 Clear 合成画出），提交时合成一次擦除。
  ⚠️ `_apply_erasers` 里 ribbon 缓存键必须含**橡皮序号**（同宽度的两个橡皮中心线不同，
  只按宽度缓存会复用错路径）。改这条链路后跑 `_verify_shapes.py` [37]。
- **多页与会话**：`_pages = [{file, strokes, undo}]`、`_page_index`、注册表 `pages.json`；
  每页一个 `canvas_*.db`；**历史页面 = `data` 目录里未打开的 `canvas_*.db`**。
- **落盘精度**：`points` 的 x,y 存库时统一取 **2 位小数**（`_q_pts()` / `_q2()`，在 `add_stroke` /
  `insert_stroke` / `update_stroke` 三处，`pat` 同规则），pressure 不动；**只在落盘层取整，内存几何保持原精度**
  （否则抛物线的 1e-9 级不变量断言会被打挂）→ 重启/切页读回与内存相差 ≤ 0.005 px，属预期。
- **撤销栈 = 内存栈 + `ops` 表（持久化）**：`_undo_stack` 每页一份；`ops` 表与它**一一对应**——
  `_push_undo` 在 `_push_undo → log_op（返行 id）→ trim_ops(上限)`，`undo()` 会 `delete_op` 删掉该行，
  重开存档时 `_restore_undo_from_ops()` 从 ops 重建（仅当内存栈为空）。上限来自设置 `undo_max_steps`
  （默认 30，0~100，0=关闭，另受 `_UNDO_MAX_OPS=400` 硬顶与 24MB 字节预算约束）。
  **改撤销链路时注意**：ops 行不删就会让“已撤销的操作”重启后又被当成可撤销；
  `clear` 链跨文件（用 `_op_file` 避开 id 撞车）。
- 缩略图：`image://whiteboard/thumb?page=N&v=<thumbVersion>&o=<tick>`（已打开页）、
  `image://whiteboard/hist?file=<name>&v=<mtime>&o=<tick>`（历史页）。
  `v=` / `o=` **仅用于改 URL 让 Qt 图片缓存重新请求**（provider 会忽略它们）→ 新写 `Image.source` 必须带 `&v=`。
- **坐标系（视框 / viewBox 模型，改坐标相关代码前必读）**：
  - **画布坐标**（= SQLite 里的 `points`）= **首次落笔那台屏幕的逻辑像素**，永久不变；
    **视口坐标** = 当前屏幕/窗口逻辑像素（= QML 的 `mouse.x/y`）。
  - `meta` 只存**内容框** `frame_x/y/w/h`（创建时屏幕逻辑尺寸、原点 0,0，**永不修改**）+ 视口快照 `view_*`（仅记录）；
    **不存 `device_pixel_ratio`**，缩放 `viewScale = 屏幕宽 / 视口宽` 现算。
  - 映射：`视口 = (画布 − 视口原点) × viewScale`；分辨率变化时视口 = 内容框补足到新宽高比 + 原点前移 `Δ/2`
    （内容居中、不截断）。推导入口 `_fit_view()`，**每次都从 `frame_*` 现算，不得在旧视口上累加**（会越切越小）。
  - **新增任何 `@Slot`/`@Property` 涉及几何量时**：入参在槽首 `x, y = self._v2c(x, y)`（宽高 `/ self._view_s`），
    出参用 `self._c2v/_c2v_pairs/_c2v_flat`；内部互相调用必须走「画布实现」（`_begin_focus_probe` /
    `_drag_focus_probe` / `_apply_transform`），**不要调回槽**（会二次转换）。
  - 绘制：烘焙图 `_image` 尺寸 = `_canvas_size`（视口），所有 `QPainter(self._image/_plain/预览图)`
    都要 `self._apply_view(painter)`；**图层预烘焙 `_stroke_layer` 不能加变换**（保留整数 blit 优化）。
  - **UI 尺寸必须按屏幕像素恒定**：提示胶囊锚点距离（`_PF_HINT_R = 28`）、端点手柄命中半径（16）
    这类"界面尺寸"写的是**屏幕 px** → 参与画布坐标计算时必须 `/ self._view_s`
    （范例：`_pf_bisect_pt(..., _PF_HINT_R / _view_s)`、`hitLineEndpoint` 里的 `r = 16.0 / _view_s`）。
- 危险区域——改前先读相关测试：
  - **两阶段图形 / 坐标系**：`_tf_*`（3744-3748）、`_ax_*`（3768-3771）是 `WhiteboardBackend` 的**状态字段**，
    **不是方法前缀**（`def _tf_` / `def _ax_` 全文件 0 个，按前缀搜会一无所获）。
    真正入口：`beginFocusProbe` / `dragFocusProbe` / `endFocusProbe` / `finishFocusStage` / `_commit_focus_stage` /
    `_refresh_solid_stage`，坐标系 `_end_axes` / `_move_axes` / `_commit_axes` / `_refresh_axes_stage`；
    两者都由 `beginLine` / `moveLine` / `endLine` 分派。
  - **多边形随心画**：`_pf_begin` / `_refresh_polfree` / `_pf_end_drag` / `_pf_commit_closure` / `_pf_finish`
    （+ 模块级 `_pf_*` 几何辅助）。

## 6. 测试约定

- 测试脚本都在 `_dev/`（gitignored），每个脚本都会 `sys.path.insert(_stub)` + `chdir(_dev)` + 关掉字节码，**不要往仓库根目录写产物**。
- 新功能/修 bug 必须补断言（直接加在对应 `_verify_*.py` 里），断言名写清"验证什么 + 期望值"。
- **打印/断言名里禁止 GBK 不能编码的字符**（典型：`−` U+2212、`²`）→ 用 `-` 和 `^2`，否则控制台 `UnicodeEncodeError`，报错行会指向 `check()` 而看起来像语法错误。
- QML 测试只跑 offscreen，**字体不渲染**（文字测不到，只能断言布局/属性）；视觉问题用截图人工看。
- PySide6 侧读 QML 的注意点：`QQuickWindow` 没有 `childItems()`（要从 `contentItem()` 走）、
  `Loader` 没有 `item()`（按 `objectName` 找）、JS 数组是 `QJSValue`（要 `.toVariant()`）、
  `Rectangle` 的 `border` 分组属性读不到（**把值提成 readonly property 再断言**）。

## 7. 同步安装副本（改完必须做）

1. `main.py`、`qml/**` 直接用 `Copy-Item` 覆盖安装副本里的同名文件（**已无任何例外**：
   `ShapeMenu.qml` 的 `chipRow.spacing` 已于 2026-10-31 定稿为 `0` 并回写源码，两侧字节一致）；
3. 同步后逐文件比对 MD5 并报给用户；
4. `_dev/` 与测试脚本**永远不要**同步到安装副本。

**打包排除项**（CI 打 tag 时由 `.github/workflows/release.yml` 的 “Remove files not meant for packaging” 步骤执行）：
`previews/`、`settings.json`、`log/`、`__pycache__/`、`*.egg-info/`、`.github/`、`.gitignore`、
**`AGENTS.md`、`TASK_STATE.md`**。`_dev/` / `docs/` 本身不入库，天然不进包。
`cw-plugin-pack` 会把 `pyproject.toml` 的 `dependencies` 安装到包内 `libs/`，所以**不要把主程序自带的
ClassWidgets SDK 写进 dependencies**；打包器还**默认忽略所有 `*.pyd`**（所以 sqlite 回退扩展用 `.pyd.bin`），
`*.dll` 会正常打包。改打包配置后按 `_dev` 的方式用一个只含 git 跟踪文件的临时目录
跑一次 `python -m ClassWidgets.SDK.tools.packager` 检查包内容（`AGENTS/TASK_STATE` 不应出现、`libs/` 只应有
`perfect_freehand` + `_sqlite3_fallback`）。

## 8. Agent 工作流

- 主 Agent（唯一调度者/账本维护者）：`.github/agents/orchestrator.agent.md`
- 子 Agent：`.github/agents/explorer.agent.md`（只读探索）、`.github/agents/reviewer.agent.md`（独立审查）、`.github/agents/releaser.agent.md`（发版）
- 长期记忆：`.github/agents/memory/index.md`（索引 + 硬约束）、`.github/agents/memory/design-system.md`（前端 token）
- 任务账本：`TASK_STATE.md`（每个任务开始填、结束更新）
- 未发布改动日志：`docs/CHANGELOG-unreleased.md`（每轮任务结束追加；发版后由 git-cliff 接管）

**标准顺序**：读 `AGENTS.md` + 记忆 + 账本 →（按需）Explorer → 定契约并实现 →
测试（六套 + render）→ 截图（前端）→（按需）Reviewer → 修复 → 更新账本/日志 → 同步安装副本 → 汇报。

## 9. Git 与发版（硬约束）

- **开发过程中禁止 `git commit` / `git push` / `git tag`**：提交与推送由仓库作者本人完成，Agent 只负责把改动留在工作区并写好日志。
- 发版只在**用户明确要求**时由 `Releaser` agent 执行（改两处版本号 → commit → 打 tag → push 触发 CI）。
- 不手动构建 `.cwplugin` / `.zip`，不手动创建 GitHub Release。

## 10. 每轮任务收尾清单

- [ ] 六套离屏回归全 PASS + `_dev\_render_menu.py` 差异全 0
- [ ] 前端改动：截图自查（`DM_SHOT=1`）
- [ ] 同步安装副本 + 报 MD5
- [ ] 更新 `TASK_STATE.md`（测试结果 / 变更记录 / 未决问题）
- [ ] 仓库事实有变化 → 更新 `AGENTS.md` 和/或 `.github/agents/memory/*`
- [ ] 在 `docs/CHANGELOG-unreleased.md` 追加本轮条目
- [ ] **不提交 git**

## 11. 注释约定（2026-12-06 起）

- 只写“为什么/约束/坑”，不写“做了什么”；docstring 优先单行，复杂函数 ≤3 行。
- 不保留“用户要求/原来/实测/曾尝试”等历史叙事；防踩坑警告压成一句“勿改：…”。
- 改注释必须代码零变化：Python 去 docstring 后 AST 一致、QML 剔注释后逐行一致，再跑六套回归。
