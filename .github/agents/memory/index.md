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
   ② 页面背后铺一个 `MouseArea{ objectName:"blankFocusCatcher" }`（`anchors.fill` 容器），
   点击时 `pageLoader.item.forceActiveFocus()`；③ `SpinBox` 的 `value` 只在 `editingFinished` 更新，
   要“输入即保存”必须 `Connections{ target: contentItem; function onTextEdited(){...} }` 手动回写。
   测试：离屏下 `SettingExpander` 的 content **默认不实例化**（先 `setProperty("expanded", True)` 再 pump）；
   SpinBox 类名是 `SpinBox_QMLTYPE_*`（不是 `QQuickSpinBox`）；点击坐标要映射到 wrapper `Window.contentItem()`。
   断言在 `_verify_shapes_qml.py` [S2]。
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
