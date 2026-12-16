# 仓库长期记忆 · 索引

> 谁维护：**只有主 Agent（`orchestrator`）能写**；子 Agent 只能建议。
> 读的时机：每次任务开始（本文件必读）；涉及前端时再读 `design-system.md`。
> 与其他文件的分工：`AGENTS.md` 是入口与硬约束，`TASK_STATE.md` 是"这一轮"的账本，
> 这里放**跨轮次仍然成立的事实**（易踩的坑、验证手法、环境事实）。

## 本目录文件

| 文件 | 内容 | 何时读 |
|---|---|---|
| `index.md`（本文件） | 索引 + 硬约束速查（坑、验证手法、外部依赖） | 每个任务开始 |
| `design-system.md` | 前端设计 token：配色、尺寸、圆角、图标、动画参数 | 任何 QML 改动 |

## 硬约束速查（踩过的坑，别再踩）

**QML / Qt**
1. `import RinUI` 后的裸 `Text` 是 RinUI 包装件（自带 `color` / 固定行高）→ 需要精确字号颜色时用 `QQ.Text`（`import QtQuick 2.15 as QQ`）。
2. `Icon` 名字写错**不报错只渲染空白**；只认 `*_20_regular` / `*_20_filled`，必须在 `RinUI/assets/fonts/FluentSystemIcons-Index.js` 里能搜到。
3. `Rectangle` 不支持逐角圆角；`Shape` + `ShapePath` 可以（只给需要的边描边时用"填充路径 + 开放描边路径"两段）。
4. RinUI **没有导出 `ScrollView`**（qmldir 里只有 `ScrollBar` / `ScrollViewer`）→ 要 RinUI 默认滚动条就用 `Flickable` + `ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }`。
5. **不要在信号处理器里同步销毁正在发信号的项**（如 `Loader.source = ""`）：后续 JS 语句会被静默中断 → 先做业务动作，再用 `Qt.callLater()` 卸载。
6. 需要"弹簧滑动"的指示条要用**两端各自跑**的 4 段 `NumberAnimation`（先行端 `OutCubic`、跟随端 `InOutQuad` 且时长更短）；**不要**用 `Behavior` + 按方向绑定 `easing`（绑定只求值一次，反向会错）。
7. 尺寸用整数；`Icon.size` 是 `int`，表达式会被截断（不四舍五入）。

**PySide6 测试侧**
8. `QQuickWindow` 没有 `childItems()` → 从 `win.contentItem()` 走；`Loader` 没有 `item()` → 按 `objectName` 找；
   JS 数组是 `QJSValue` → `.toVariant()`；`Rectangle` 的 `border` 分组属性读不到 → 把值提成 QML `readonly property`。
9. offscreen 下**字体不渲染**：文字相关只能断言 `text` 属性，视觉靠截图人工看。
10. 断言名/打印串里禁止 GBK 不能编码的字符（`−` U+2212、`²` …）→ 用 `-`、`^2`；否则 `UnicodeEncodeError` 会把 traceback 指到 `check()` 上，看着像语法错误。

**后端（`main.py`）**
11. `_tf_*` / `_ax_*` 是 `WhiteboardBackend` 的**状态字段**，不是方法前缀（`def _tf_` / `def _ax_` 全文件 0 个）；
    找入口要搜 `beginFocusProbe` / `_commit_focus_stage` / `_commit_axes` / `_refresh_axes_stage`。清单见 `AGENTS.md §5`。
12. `WhiteboardImageProvider.requestImage` **完全忽略 `v=` / `o=` 参数** —— 它们只是用来改 URL 字符串，
    让 Qt 的图片缓存重新发起请求。新写 `Image.source` 必须带 `&v=<version>`，否则内容变了也不刷新。
    现状（2026-10-29 复核，**不是缺陷**）：`DataManagerPanel.qml:533-535`、`:577-579`、`PageListMenu.qml:194-195`
    都已带 `&v=` + `&o=`；`PageTile` 另设 `cache: false`，`_dev/_verify_shapes_qml.py` 有断言守护。
    **URL 是跨行拼接的** —— 单行 grep 只看首行会误判成"缺参数"（曾经误报过一次）。
13. 多页/存储的"不可逆"点：`_save_page_registry` 是直接 `open(...,"w")` + `json.dump`（非原子、异常只记日志）；
    `deletePage` 删页**不可撤销**（先 `StrokeStore.remove_file`）。改这两处前先想好失败回滚。
14. 坐标系是**两级矩形**：`frame_*`（内容框，永不改）+ 视口（每次现算）。两条最容易踩的坑：
    ① 分辨率自适应**不能在上次视口上累加 Δ**（来回换屏会把内容越缩越小）→ 一律从内容框现算；
    ② 坐标取 2 位小数**只能在落盘层**（内存取整会打挂 1e-9 级几何断言）。
    "界面 px"常量（胶囊 28px、手柄命中 16px）参与画布计算必须 `/ viewScale`。详见 `AGENTS.md §5`。

**同步与环境**
15. 安装副本同步：`main.py` / `qml/**` 直接 `Copy-Item` 覆盖即可（**已无例外文件**；
    `ShapeMenu.qml` 的 `chipRow.spacing` 已定稿为 `0` 并写进源码）。不要用 `Set-Content -Encoding UTF8`
    写 QML（会加 BOM / 改行尾）；要改就改源码再整体同步。
16. 用户会**直接改安装副本**里的 QML（微调像素）→ 开工前先对比源与副本，必要时先把副本回灌到工作区再改。
   2026-10-31 已把副本里的两处手改回灌回源码（`EraserMenu.qml` 的 `height 104`/`spacing 4`、
   `DataManagerPanel.qml` 的 `cardPadBottom 0`），同一天 `ShapeMenu.qml` 的 `chipRow.spacing` 也按作者
   确认改为 `0` 并写进源码 → **现在全库源码与副本逐文件一致，不再有任何例外**。
17. 撤销栈是**双份的**：内存 `_undo_stack` + 落盘 `ops` 表，两者必须**一一对应**（撤销删行、超限裁行）；
   漏删会让"已撤销的操作"重启后又变成可撤销。上限由设置 `undo_max_steps`（默认 30，0~100，0=关闭）控制。
   改撤销相关逻辑后至少跑 `_verify_memory.py` 的 [U] 段。
18. 可编辑 `ComboBox`（`editable: true`）必须让 `currentIndex` 与 `editText` **保持一致**：
   只改 `editText`、`currentIndex` 留在 0 时，Qt 会在失焦/页面卸载时把 `editText` 冲回
   `textAt(currentIndex)`（= 第一项），如果失焦时又 commit 就会把错值写进设置（真实 bug：
   「最大撤销步数」切页回来变 50）。做法：先 `currentIndex = model.indexOf(text)`（不命中则 -1）再写 `editText`。
   另外：**输入即 `setXxx` 落库**，不要只依赖 `onActiveFocusChanged` —— Loader 卸载页面时它常常不触发
   （真实 bug：手输的撤销步数切页丢失）。也别用 QML `Timer` 做防抖：离屏/无窗口页里不触发（实测）。19. **文本框“回车/点空白 → 失焦并保存”在 Qt Controls 里不是免费的**：`TextField`/`SpinBox`/`ComboBox`
   回车**不会**放开焦点（`editingFinished` ≠ 失焦），普通 `Item`/`Flickable` 也**不接受焦点**，
   点空白抢不走焦点 → 输入既不保存、焦点还赖在框里（真实 bug：设置页所有文本框）。
   配方：① 每个可编辑控件在 `onAccepted`/`onActivated` 末尾 `root.forceActiveFocus()`；
   ② **在 `contentItem` 最上层**放 `MouseArea{ objectName:"blankFocusCatcher" }`，`onPressed` 里
   **先 `mouse.accepted = false` 再**抢焦点 —— 不消费事件就不影响按钮/下拉/滚动拖拽/关闭按钮，
   同时能收到任意位置的点击；再 `anchors.margins: -30` 盖住 Dialog 自身内边距（实测左右各 24）。
   反面教训：把兜底区铺在**页面背后**（Loader 下面）看似“让控件先拿”，实际只盖住设置页那块，
   点标题栏/底部留白/侧边栏都收不到，用户体感“问题依旧”。
   ③ `SpinBox.value` 只在 `editingFinished` 更新，要“输入即保存”必须
   `Connections{ target: contentItem; function onTextEdited(){...} }` 手动回写。
   测试：离屏下 `SettingExpander` 的 content **默认不实例化**（先 `setProperty("expanded", True)` 再 pump）；
   SpinBox 类名是 `SpinBox_QMLTYPE_*`（不是 `QQuickSpinBox`）；点击坐标要映射到 wrapper `Window.contentItem()`；
   **必须用真实 `QTest.mouseClick`/`QKeyEvent` 验证**（直接调 `forceActiveFocus()` 会掩盖“点不到”的缺陷）。
   断言在 `_verify_shapes_qml.py` [S2]。
20. 笔迹中心线 = 向心 Catmull-Rom（`_CR_ALPHA=0.5`）→ 三次贝塞尔；控制臂先乘 `_CR_ROUNDNESS=1.3`
    （等距臂长 ≈0.43 弦长 ≈ 115° 弧的理想贝塞尔）再按 `_CR_ARM_LIMIT=0.70` 钳制，最后做
    **反向臂修正**（臂与弦点积 <0 → 沿弦 1/3）：稀疏采样出现"长段夹 2~3px 极短段"（笔尖折返）时，
    切向量会与弦反向 → 贝塞尔折回成针尖/小环（实测曲率半径 0.01px）。凸曲线永不触发该修正。
    放大臂长只为弯道更圆润，**不增加采样点、不增加跟手延迟**；改常数后跑 `_verify_shapes.py` [32][34]。
21. 绘制延迟的大头（2026-12 实测）：活动笔划每次 move **整条重建** perfect-freehand 轮廓（无 id 不缓存，
    O(n)）+ 整幅 `QImage.copy()` + QML 每次改 `Image.source` 导致**整幅纹理重传**
    （1920x1080 ≈8MB/帧、4K ≈33MB/帧）。n=960 时 `_redraw_active` 已 6.6ms（1536x960）。
    **连带后果（重要）**：事件循环一忙，Windows/Qt 就合并丢掉中间的鼠标 move → 快速书写时
    有效采样率骤降（真机每笔只剩 3~19 点、间距 50~400px），笔迹看起来"像折线"。
    这不是渲染 bug（曲线叠上去完全重合），只能靠降单帧成本 / 换 `QTabletEvent` 提高采样率。
    优化方案见 `TASK_STATE.md`「未决问题」。
22. 进行中的笔划是**多条并存**的：单指 `_active` + 多指 `_touch_strokes`（pid → 每指状态）。
    `_redraw_active()` 画全部在画笔划；`_base` 只含已完成笔划，所以**新增/提交一笔后必须走
    `_live_begin()` / `_live_commit_finish()`**，不要直接操作 `_base`（否则多指时旧画面会残留）。
    多指槽：`beginStrokeT/moveStrokeT/endStrokeT/cancelStrokeT`；撤销按各指 `endStrokeT` 的时刻入栈。
23. 圈选路径**必须用后端平滑后的多边形**（`_smooth_closed_path` → `_sel_poly` 判定 +
    `selectionLassoPath` 给 QML 画虚线）。QML 里再自己用原始鼠标点画会出现"看到的圈 ≠ 选中的范围"。
    包围盒任一轴 <40px 的圈选不平滑（判定边界保持原样）。
24. 橡皮**指示圆可以有多个**（每指一个）：`root.eraserCircles` ← `touchDrawArea.unitCircles`；
    尺寸 `max(32, 触控点直径*1.25)`（≤160，**不得小于默认 32**；直径依次取 `ellipseDiameters`(Qt6) / `diameter` / `area`）。中心距 <72px 的橡皮触控点
    合并成**一个大橡皮**（外接圆恰好圈住它们）→ 走 `beginEraserCluster/moveEraserCluster/
    endEraserCluster`（后端按同宽段拆预览、提交合成**一条**撤销）。`_apply_erasers` 的
    ribbon 缓存键必须含橡皮序号，否则两个同宽橡皮会复用同一条 ribbon（已踩过）。
25. 速度→粗细（笔触仿真）**很容易调得"太钝"**：`p = 1 - t^curve`，`curve` 越接近 1 压力掉得越慢
    （旧值 0.85 + `v_fast` 1800 → 300~400px/s 时压力仍 0.77~0.83，线宽 ≈最粗 85% → 用户
    反馈"永远最粗"）。现三档 `curve=0.5`、standard `v_slow=20 / v_fast=1100`。
    调参后必须核对**常见书写速度（200~800px/s）**的线宽，别只看极慢/极快两端；
    断言在 `_verify_shapes.py` [38]（含"同点列只改时间戳"的端到端墨量对比）。
26. **强调色（主题色）不跟随主程序 = 自建引擎缺 `ThemeManager` 上下文属性**：RinUI 的
    `Utils`/`Theme` 是**每个 QML 引擎各一份**的单例；`RinUIWindow.load()` 会给自己的引擎
    `setContextProperty("ThemeManager", ...)`，RinUI 的 `Theme` 单例据此在创建时把
    `Utils.primaryColor` 设成 `RinConfig["theme_color"]`。插件自建的 `QQmlApplicationEngine`
    没这一步 → 强调色退回 RinUI 内置 `#00CBD0`（设置页的 Switch/RadioButton/ComboBox/
    输入框聚焦边框全用 `Utils.primaryColor`）。修法两件事缺一不可：
    `_inject_rin_theme_manager(engine)`（`engine.load` 之前）+ 用到强调色的窗口里
    `Binding{ target: Utils; property:"primaryColor"; value: lessonsBackend.themeAccent;
    when: lessonsBackend.themeAccent !== "" }`（RinUI 不会自己传播改色）。
    `themeAccent` 由 1s 轮询同步（主程序设置页改色只写 `RinConfig`、**不发信号**），
    配置未 init 时回退 `RinUI` 的 `DEFAULT_CONFIG["theme_color"]`（否则 Theme 单例写出
    `"transparent"`，控件会看不见）。断言 `_verify_shapes.py` [39] / `_verify_shapes_qml.py` [S3]。
27. **胶囊条 = 主程序小组件总宽**（`uiWidth = max(_ui_width, 1)`），x 与宽度都按总宽算 → 左右缘与主程序
    小组件对齐。历史上为主程序错位曾右缘内收 10px（`UI_RIGHT_INSET`），主程序修复后已于 2026-12-16 移除；
    勿再引入内收。`_ui_width` 是主程序总宽（`_update_widgets_width` 的变更检测、`update_position`
    的锚点换算都用它）。
    描边走 `qml/CapsuleBorder.qml`（外 1px 灰渐变 + 内 1px 对角亮渐变，照搬主程序默认主题
    `Widget.qml`），`borderWidth = 1 * scaleFactor`。
    ⚠️ **踩过的坑**：`anchors.margins` / `radius` 若为 **NaN**（QML 测试桩没给
    `scaleFactor` / `widgetRadius` / `bgOpacity`），Qt Quick 布局会**死循环**——
    `_verify_shapes_qml.py` 会在窗口 `visible: true` + `pump()` 处卡死、CPU 100%，
    看起来像"新组件有 bug"。桩必须给真实数值。
28. **右键菜单（RinUI `Menu`）在外部按下时可能已被系统关掉**，主窗口只收到 release 又调
    `openAt` → 菜单关了又立刻重开（全屏右键反复弹出）。`qml/RightClickMenu.qml` 的修法：
    - `lastClosedAt` 300ms 冷却：刚关闭的点击不再打开；
    - mask/置顶用同一实例只占一份的 `overlayHeld` + `onVisibleChanged` 配对释放，
      **不要**依赖 `open()`/`onClosed` 严格配对（重开时 `closed` 可能丢失 → `_mask_hide_refs`
      泄漏 → mask 永不恢复、全屏右键都能触发插件菜单）。断言 `_verify_shapes_qml.py` [S5]。
29. **Windows 上「置底 → 置顶」直接 `setFlags(Top)` 不生效**：窗口 flags 已是 topmost，但原生
    `WS_EX_TOPMOST` 仍为 false（重启插件才正常）。`_apply_layer_flags` 必须先 `setFlags(base)` 清成普通窗口
    （必要时先 `SetWindowPos(HWND_NOTOPMOST)`）再置顶；用 `_layer_applied_top/bottom` 记录上次实际应用状态，
    防 QML flags 绑定抢先写入 top；`_sync_window_layer` 每秒重申。验证：`GetWindowLong(GWL_EXSTYLE) & WS_EX_TOPMOST`。
30. **贴边隐藏动画（500ms）与特殊模式**：hide.state 生效到真正 hide 之间 `edgeHiding=true`，顶栏按钮/悬停输入层
    点击都要忽略；动画中切特殊模式必须取消延迟 hide，否则退出后胶囊可能永久隐藏。退出特殊模式后
    `_sync_hide_visibility` 要在窗口已隐藏时恢复 show，并重算 `update_position()`（`uiOpacity`）；特殊模式
    uiLoader 的 opacity 恒 1。断言 `_verify_bugfix.py` [9] / `_verify_shapes_qml.py` [S7]。
31. **悬停渐隐的透明输入标志必须由 QML `flags` 绑定输出**（`lessonsBackend.mode=normal && hoverFade`）。
    只在 Python `setFlag(Qt.WindowTransparentForInput)` 不够：`FullScreenWindow.qml` 的 flags 绑定在 mode/popupOpen/
    图层变化时重新求值，会把不在返回值里的标志清掉 → 窗口又能被点中/抢焦点。另：`_sync_window_layer` 每秒
    重跑 `_sync_hide_visibility + _sync_hover_fade` 自愈。断言 `_verify_shapes_qml.py` [S8]。
32. **贴边显隐的透明残留**：快速反复切换可能留下“窗口可见但 `uiOpacity=0`”或“标记已隐藏但窗口还在”。
    修复原则：`_sync_hide_visibility` 在 hide=false 且可见但 opacity=0 时 `update_position()`；hide=true 时强制
    opacity=0；`_do_edge_hide` 以主程序当前 `hide.state` 为准兜底。断言 `_verify_bugfix.py` [9]。
33. **发布包内容**：`cw-plugin-pack` 会复制整个插件目录（只忽略它内置的少量模式，不认 `.gitignore`），
    并把 `pyproject.toml` 的 `dependencies` 用 pip 装进包内 `libs/`。所以：
    - 仓库文档/账本必须在 CI 打包前删除（`release.yml` 已 `rm -f AGENTS.md TASK_STATE.md`）；
    - **不要把 ClassWidgets SDK 写进 `dependencies`**（主程序已提供；否则包内 `libs/` 会多出 SDK+pydantic/click
      约 8MB，且 `libs/` 被 `sys.path.insert` 后可能遮蔽主程序 SDK）；`.gitignore` 对这类误落依赖有兜底忽略。
    改打包配置后用 `git ls-files` 复制到临时目录模拟 CI 打包验证内容。
34. **打包版主程序普遍没有 sqlite3**（实测 2.0.0.0、2.0.1.0 的 PyInstaller 包都没有；主程序自身不 import
    它，PyInstaller 不会自动收集）。插件 `main.py` 用「先 stdlib、失败才回退」：回退目录
    `libs/_sqlite3_fallback/` 内含 CPython 3.12 的 `sqlite3` 包、`_sqlite3.pyd.bin`、`sqlite3.dll`。
    扩展名必须 `.pyd.bin`，因为 `cw-plugin-pack` 默认忽略 `*.pyd`；回退时用 `ExtensionFileLoader` 手动加载。
    新版主程序若是打包版同样可能没有 sqlite3；源码/开发环境自带。验证方式见 `AGENTS.md §3` 的“旧版主程序”
    与 `_verify_bugfix.py` [11]。
35. **设置窗口打开期间不能整窗 hide**：设置对话框挂在 `FullScreenWindow` 里，而贴边/迷你隐藏会
    `window.hide()` 把对话框一起藏掉。`Plugin._settings_dialog_open` 打开时所有 hide 路径（`_do_edge_hide`、
    `_do_mini_hide`、`_sync_hide_visibility`、`_sync_mini_auto_hide`）只让胶囊 `uiOpacity=0`、保持窗口显示；
    关闭后恢复。`SettingsDialog.openDialog/onClosed` 必须通知后端；`openSettingsDialog` 先 show 再排队
    `openDialog`。悬停渐隐与 QML flags 的 `WindowTransparentForInput` 都要排除 `settingsDialogOpen`
    （`holdTopmost` 会重算 flags）。断言：`_verify_bugfix.py` [9b]、`_verify_shapes_qml.py` [S8e/f]/[S9a/b]。
36. **别让整屏透明浮层被主程序当成全屏窗口**：主程序 `AutoHideTask` 在前台窗口矩形四边 2px 内盖满主屏时
    判定“全屏”，并据此把 `hide.state` 置 true；插件 `FullScreenWindow` 一般模式是整屏透明浮层，右键菜单/
    设置页让它成为前台就会误触发（胶囊被自动隐藏）。解法：一般模式 `height = Screen.height - 6`（宽度满屏、
    特殊模式仍真全屏），右键菜单边界用父窗口尺寸。新版主程序还会记住被判定过的 hwnd，所以必须一开始就
    不满足全屏条件。断言 `_verify_shapes_qml.py` [S8g]；实机用 `hide.fullscreen=true` 验证。
## 验证手法（照抄即可）
- 六套回归 + `_dev\_render_menu.py`（「差异采样点: 0」+ 墨量比 ≈1.000）见 `AGENTS.md §3`。
- 像素/几何问题的"对照实验"：先正常跑一遍，再手工复现旧状态，证明断言能抓到原来的 bug（而不是碰巧通过）。
- 加断言前先想清楚**可观测的量**：布局 → 属性/几何；绘制 → 采样点颜色/墨量；交互 → 桩记录的方法调用序列。
- 中文路径下给 QML `Image.source` 传本地文件要用 `QUrl.fromLocalFile(path).toString()`（否则 URL 非 ASCII 可能加载失败）。

## 外部依赖（别改、别打包）
- `_research_extract/`：主程序反编译参考，只读。
- `.venv/Lib/site-packages/RinUI`：第三方 UI 库，**不要改**；需要覆盖就在插件里放同名组件。
- `_dev/`：本机开发工具（gitignored），永不进安装副本。

## 维护规则
- 只写"跨轮次成立"的事实；一次性的调试过程写进当轮 `TASK_STATE.md` 的「变更记录」。
- 与 `AGENTS.md` 重复的条目以 `AGENTS.md` 为准，这里只保留"容易忘、代价高"的。
- 事实变化（新增约束、坑被填平）时**直接改这里**，不要追加历史段落。
