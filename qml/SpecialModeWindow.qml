import QtQuick 2.15
import RinUI
import QtQuick.Window 2.15
// specialmode 子目录经相对导入；QtQuick.Window 必须在 RinUI 之后 import，
// 否则根 Window 解析成 RinUI 带系统控件的 Window。
import "specialmode"

// 特殊模式全屏窗口：由 Python 端 show()+FullScreen 显示；
// 不能写 visibility:FullScreen（会覆盖 visible:false，创建即显示）。
Window {
    id: root
    visible: false
    // flags 完全由 Python 端 setFlags 控制；QML 常量 flags 在部分环境创建时不生效会露标题栏。
    color: "transparent"
    x: 0
    y: 0
    width: Screen.width
    height: Screen.height

    Rectangle {
        id: backgroundLayer
        anchors.fill: parent
        color: lessonsBackend.mode === "whiteboard" ? "white" : "black"
        Behavior on color {
            ColorAnimation { duration: 400; easing.type: Easing.OutCubic }
        }
    }

    // 笔迹显示（仅交互智能平板）：后端烘焙 QImage，imageVersion 递增刷新 source；
    // 位于课程条之上，菜单/工具栏之下。
    Image {
        id: whiteboardImg
        objectName: "whiteboardImg"
        anchors.fill: parent
        visible: settingsBackend.getString("device_type") === "interactive_panel"
        source: "image://whiteboard/canvas?v=" + whiteboardBackend.imageVersion
        z: 40
        smooth: true
    }

    // 橡皮指示圆可多个：多指各一，中心距 < eraserMergeDist 合并成外接大圆；默认 32px，触控面大时放大但不小于默认。
    readonly property int eraserBaseSize: 32
    readonly property real eraserMergeDist: 72
    property var eraserCircles: {
        if (lessonsBackend.activeTool !== 2) return []
        var list = touchDrawArea.unitCircles
        if (list && list.length > 0) return list
        if (drawingArea.penDown)
            return [{ x: drawingArea.lastPt.x, y: drawingArea.lastPt.y, d: eraserBaseSize }]
        return []
    }
    // 固定 10 个 delegate（最大触点数），只改属性 → 高频移动不重建项。
    Repeater {
        objectName: "eraserIndicators"
        model: 10
        delegate: Rectangle {
            objectName: "eraserIndicator"
            readonly property var info: (index < root.eraserCircles.length)
                                        ? root.eraserCircles[index] : null
            readonly property int d: info ? Math.max(4, Math.round(info.d)) : 4
            width: d
            height: d
            radius: Math.round(d / 2)
            color: "white"
            border.width: 1
            border.color: "black"
            z: 45
            visible: info !== null
                     && settingsBackend.getString("device_type") === "interactive_panel"
            x: info ? Math.round(info.x - d / 2) : 0
            y: info ? Math.round(info.y - d / 2) : 0
        }
    }

    // 蓝色 1px 虚线引导线（共用 Canvas）：图形吸附/圆半径/椭圆焦点/缩放等比例/多边形缺口；
    // 后端给扁平多段，虚线手绘（setLineDash 不可靠）；缺口被吸附时走 gapInk。
    Canvas {
        id: figureSnapGuide
        objectName: "figureSnapGuide"
        anchors.fill: parent
        z: 46
        property var guide: {
            var g = whiteboardBackend.figureSnapGuide
            if (g !== undefined && g !== null && g.length >= 4) return g
            var s = whiteboardBackend.scaleAspectGuide
            return (s !== undefined && s !== null && s.length >= 4) ? s : []
        }
        readonly property color guideColor: "#1E88E5"
        // gapInk：缺口被等长/平行吸附时，按笔迹颜色/粗细画实线 + 外侧 2px 蓝（60% 不透明，真描边）。
        readonly property bool gapInk: whiteboardBackend.figureSnapBoldGuide === true
                                       && String(whiteboardBackend.figureGapColor || "") !== ""
        readonly property real gapW: Math.max(0.5, whiteboardBackend.figureGapWidth || 4.0)
        readonly property real gapAlpha: 0.6
        readonly property int guideWidth: 1
        readonly property int dashLen: 7
        readonly property int gapLen: 6
        visible: guide !== undefined && guide !== null && guide.length >= 4
        onGuideChanged: requestPaint()
        onGapInkChanged: requestPaint()
        onWidthChanged: requestPaint()
        onHeightChanged: requestPaint()
        onVisibleChanged: requestPaint()
        Component.onCompleted: requestPaint()
        function dashLine(ctx, x0, y0, x1, y1, dashPx, gapPx) {
            var dx = x1 - x0, dy = y1 - y0
            var len = Math.hypot(dx, dy)
            if (len < 1) return
            var ux = dx / len, uy = dy / len
            var t = 0
            while (t < len) {
                var e = Math.min(len, t + dashPx)
                ctx.beginPath()
                ctx.moveTo(x0 + ux * t, y0 + uy * t)
                ctx.lineTo(x0 + ux * e, y0 + uy * e)
                ctx.stroke()
                t = e + gapPx
            }
        }
        onPaint: {
            var ctx = getContext("2d")
            ctx.clearRect(0, 0, width, height)
            if (!visible) return
            var n = Math.floor(guide.length / 4)
            var s
            if (gapInk) {
                ctx.lineCap = "round"
                ctx.globalAlpha = gapAlpha
                ctx.strokeStyle = guideColor
                ctx.lineWidth = gapW + 4.0
                for (s = 0; s < n; s++) {
                    ctx.beginPath()
                    ctx.moveTo(guide[s * 4], guide[s * 4 + 1])
                    ctx.lineTo(guide[s * 4 + 2], guide[s * 4 + 3])
                    ctx.stroke()
                }
                ctx.globalCompositeOperation = "destination-out"
                ctx.lineWidth = gapW
                for (s = 0; s < n; s++) {
                    ctx.beginPath()
                    ctx.moveTo(guide[s * 4], guide[s * 4 + 1])
                    ctx.lineTo(guide[s * 4 + 2], guide[s * 4 + 3])
                    ctx.stroke()
                }
                ctx.globalCompositeOperation = "source-over"
                ctx.strokeStyle = whiteboardBackend.figureGapColor
                ctx.lineWidth = gapW
                for (s = 0; s < n; s++) {
                    ctx.beginPath()
                    ctx.moveTo(guide[s * 4], guide[s * 4 + 1])
                    ctx.lineTo(guide[s * 4 + 2], guide[s * 4 + 3])
                    ctx.stroke()
                }
                ctx.globalAlpha = 1.0
                return
            }
            ctx.lineWidth = guideWidth
            ctx.lineCap = "butt"
            ctx.strokeStyle = guideColor
            for (s = 0; s < n; s++) {
                dashLine(ctx, guide[s * 4], guide[s * 4 + 1],
                         guide[s * 4 + 2], guide[s * 4 + 3], dashLen, gapLen)
            }
        }
    }

    // 提示胶囊：虚线边框 + 小图形 + 名称；拖手柄时锚后端探针位置，否则鼠标上方 26px。
    SnapHint {
        id: snapHint
        objectName: "snapHint"
        z: 47
        readonly property bool probeDragging: whiteboardBackend.focusProbeDragging === true
        readonly property string iconKind: visible
                                           ? String(whiteboardBackend.figureSnapIconKind || "") : ""
        visible: (drawingArea.penDown || probeDragging)
                 && String(whiteboardBackend.figureSnapKind || "") !== ""
        showIcon: iconKind !== ""
        shapeKind: iconKind
        label: visible ? whiteboardBackend.figureSnapName : ""
        shapesAspect: {
            var m = whiteboardBackend.shapeAspects
            return (m && m[shapeKind] !== undefined) ? m[shapeKind] : 1.0
        }
        lightMode: lessonsBackend.mode === "whiteboard"
        readonly property point anchorPt: {
            if (probeDragging) {
                var p = whiteboardBackend.focusProbePoint
                if (p && p.length >= 2) return Qt.point(p[0], p[1])
            }
            return drawingArea.lastPt
        }
        x: Math.max(4, Math.min(root.width - width - 4, anchorPt.x - width / 2))
        y: Math.max(4, anchorPt.y - height - 26)
    }

    // 夹角提示：无图标只显示角度；锚点为后端内角平分线上距顶点 28px 的点，胶囊以其为中心。
    SnapHint {
        id: angleHint
        objectName: "angleHint"
        z: 49
        readonly property var anchor: whiteboardBackend.figureAngleAnchor
        readonly property bool hasAnchor: anchor !== undefined && anchor !== null
                                          && anchor.length >= 2
        visible: (drawingArea.penDown || snapHint.probeDragging)
                 && hasAnchor
                 && String(whiteboardBackend.figureAngleText || "") !== ""
        showIcon: false
        shapeKind: ""
        label: visible ? whiteboardBackend.figureAngleText : ""
        lightMode: lessonsBackend.mode === "whiteboard"
        x: hasAnchor ? Math.max(4, Math.min(root.width - width - 4, anchor[0] - width / 2)) : 0
        y: hasAnchor ? Math.max(4, Math.min(root.height - height - 4, anchor[1] - height / 2)) : 0
    }

    // 横平竖直吸附的第二提示，叠在主提示上方；画线型（无主提示）时直接弹在鼠标上方。
    // ⚠️ 拖拽状态与锚点必须写 snapHint.xxx：这两个属性属于主提示，裸名会 ReferenceError。
    SnapHint {
        id: alignHint
        objectName: "alignHint"
        z: 48
        readonly property bool dragging: drawingArea.penDown || snapHint.probeDragging
        visible: dragging && String(whiteboardBackend.figureAlignKind || "") !== ""
        shapeKind: visible ? whiteboardBackend.figureAlignIcon : ""
        shapesAspect: {
            var m2 = whiteboardBackend.shapeAspects
            return (m2 && m2[shapeKind] !== undefined) ? m2[shapeKind] : 1.0
        }
        label: visible ? whiteboardBackend.figureAlignName : ""
        lightMode: lessonsBackend.mode === "whiteboard"
        readonly property point pt: snapHint.anchorPt
        readonly property real baseY: snapHint.visible
                                      ? snapHint.y
                                      : Math.max(4, pt.y - height - 26)
        readonly property bool roomAbove: baseY - height - 6 >= 4
        x: snapHint.visible
           ? Math.max(4, Math.min(root.width - width - 4,
                                  snapHint.x + (snapHint.width - width) / 2))
           : Math.max(4, Math.min(root.width - width - 4, pt.x - width / 2))
        y: snapHint.visible
           ? (roomAbove ? (baseY - height - 6) : (baseY + height + 6))
           : baseY
    }

    // 绘制鼠标区：笔/橡皮/形状工具；在课程条之上、工具栏/菜单之下，不响应右键。
    MouseArea {
        id: drawingArea
        objectName: "drawingArea"
        anchors.fill: parent
        acceptedButtons: Qt.LeftButton
        preventStealing: true
        z: 50
        property bool penDown: false
        property point lastPt: Qt.point(0, 0)
        // 形状工具（3）：按下至松开 = 一条线，松开后后端发 shapeFinished 让工具回退。
        readonly property bool shapeMode: lessonsBackend.activeTool === 3
        enabled: settingsBackend.getString("device_type") === "interactive_panel"
                 && (lessonsBackend.activeTool === 1 || lessonsBackend.activeTool === 2
                     || lessonsBackend.activeTool === 3)
                 && root.visible
        onPressed: (mouse) => {
            if (mouse.button !== Qt.LeftButton) return
            var tbi = toolbarLoader.item
            if (tbi && tbi.closeMenus) tbi.closeMenus()
            penDown = true
            lastPt = Qt.point(mouse.x, mouse.y)
            if (shapeMode) {
                whiteboardBackend.beginLine(lessonsBackend.lineStyle, lessonsBackend.penColor,
                                            lessonsBackend.penWidth, mouse.x, mouse.y)
            } else if (lessonsBackend.activeTool === 1) {
                whiteboardBackend.beginStroke(0, lessonsBackend.penColor, lessonsBackend.penWidth, mouse.x, mouse.y)
            } else {
                // 橡皮直径 32 屏幕 px → 画布单位（缩放时屏幕尺寸恒定）。
                whiteboardBackend.beginStroke(1, "", touchDrawArea.canvasSize(root.eraserBaseSize),
                                              mouse.x, mouse.y)
            }
        }
        onPositionChanged: (mouse) => {
            if (!penDown) return
            if (Math.abs(mouse.x - lastPt.x) < 1 && Math.abs(mouse.y - lastPt.y) < 1) return
            lastPt = Qt.point(mouse.x, mouse.y)
            if (shapeMode) whiteboardBackend.moveLine(mouse.x, mouse.y)
            else whiteboardBackend.moveStroke(mouse.x, mouse.y)
        }
        onReleased: {
            if (!penDown) return
            penDown = false
            if (shapeMode) whiteboardBackend.endLine()
            else whiteboardBackend.endStroke()
        }
        onCanceled: {
            if (penDown) {
                penDown = false
                if (shapeMode) whiteboardBackend.endLine()
                else whiteboardBackend.endStroke()
            }
        }
    }

    // 多指触控（仅平板 + 笔/橡皮）：每指用 pointId 独立通道；其它工具下禁用，
    // 触摸回落为鼠标事件；mouseEnabled=false 不吞真实鼠标/数位板。
    MultiPointTouchArea {
        id: touchDrawArea
        objectName: "touchDrawArea"
        anchors.fill: parent
        z: 52
        mouseEnabled: false
        minimumTouchPoints: 1
        maximumTouchPoints: 10
        enabled: settingsBackend.getString("device_type") === "interactive_panel"
                 && (lessonsBackend.activeTool === 1 || lessonsBackend.activeTool === 2)
                 && root.visible
        // pid → true（避免同一点重复 begin）
        property var activeIds: ({})
        property var eraserPts: ({})
        property var eraserUnits: ({})
        property int nextClusterId: 1
        property var unitCircles: []

        function closeMenusOnce() {
            var tbi = toolbarLoader.item
            if (tbi && tbi.closeMenus) tbi.closeMenus()
        }
        function canvasSize(px) {
            var s = whiteboardBackend.viewScale
            if (!s || s <= 0) s = 1
            return px / s
        }
        // 触控面 → 橡皮直径：Qt6 用 ellipseDiameters（部分平台 diameter/area），32 下限、160 上限。
        function touchEraserSize(tp) {
            var d = 0
            if (tp.ellipseDiameters !== undefined && tp.ellipseDiameters !== null) {
                var ew = tp.ellipseDiameters.width
                var eh = tp.ellipseDiameters.height
                if (ew > 0 && eh > 0) d = (ew + eh) / 2
                else d = Math.max(ew || 0, eh || 0)
            }
            if (d <= 0 && tp.diameter !== undefined && tp.diameter > 0) d = tp.diameter
            if (d <= 0 && tp.area !== undefined && tp.area > 0)
                d = 2 * Math.sqrt(tp.area / Math.PI)
            var s = Math.round(d * 1.25)
            return Math.max(root.eraserBaseSize, Math.min(160, s))
        }
        // 贪婪聚类：距组中心 < 72px 并入（按 pid 顺序稳定）。
        function computeGroups() {
            var ids = []
            for (var k in eraserPts) ids.push(Number(k))
            ids.sort(function (a, b) { return a - b })
            var groups = []
            for (var i = 0; i < ids.length; i++) {
                var p = eraserPts[ids[i]]
                var best = -1, bestD = 1e9
                for (var g = 0; g < groups.length; g++) {
                    var dd = Math.hypot(p.x - groups[g].cx, p.y - groups[g].cy)
                    if (dd < root.eraserMergeDist && dd < bestD) { best = g; bestD = dd }
                }
                if (best < 0) {
                    groups.push({ pids: [ids[i]], cx: p.x, cy: p.y })
                } else {
                    var grp = groups[best]
                    var n = grp.pids.length
                    grp.cx = (grp.cx * n + p.x) / (n + 1)
                    grp.cy = (grp.cy * n + p.y) / (n + 1)
                    grp.pids.push(ids[i])
                }
            }
            return groups
        }
        // 单指=自身；多指=恰好圈住它们的外接圆。
        function unitCircle(group) {
            if (group.pids.length === 1) {
                var q = eraserPts[group.pids[0]]
                return { x: q.x, y: q.y, d: q.size }
            }
            var minx = 1e9, maxx = -1e9, miny = 1e9, maxy = -1e9, rmax = 0
            for (var i = 0; i < group.pids.length; i++) {
                var p = eraserPts[group.pids[i]]
                minx = Math.min(minx, p.x - p.size / 2)
                maxx = Math.max(maxx, p.x + p.size / 2)
                miny = Math.min(miny, p.y - p.size / 2)
                maxy = Math.max(maxy, p.y + p.size / 2)
                rmax = Math.max(rmax, p.size / 2)
            }
            var cx = (minx + maxx) / 2, cy = (miny + maxy) / 2, r = rmax
            for (var j = 0; j < group.pids.length; j++) {
                var pj = eraserPts[group.pids[j]]
                r = Math.max(r, Math.hypot(pj.x - cx, pj.y - cy) + pj.size / 2)
            }
            return { x: cx, y: cy, d: r * 2 }
        }
        function openUnit(key, u) {
            var s = canvasSize(u.c.d)
            if (u.merged) {
                u.cid = nextClusterId++
                whiteboardBackend.beginEraserCluster(u.cid, s, u.c.x, u.c.y)
            } else {
                whiteboardBackend.beginStrokeT(u.pids[0], 1, "", s, u.c.x, u.c.y)
            }
        }
        function moveUnit(key, u) {
            var s = canvasSize(u.c.d)
            if (u.merged) whiteboardBackend.moveEraserCluster(u.cid, s, u.c.x, u.c.y)
            else whiteboardBackend.moveStrokeT(u.pids[0], u.c.x, u.c.y)
        }
        function closeUnit(key, u, cancelled) {
            if (u.merged) {
                if (cancelled) whiteboardBackend.cancelEraserCluster(u.cid)
                else whiteboardBackend.endEraserCluster(u.cid)
            } else {
                if (cancelled) whiteboardBackend.cancelStrokeT(u.pids[0])
                else whiteboardBackend.endStrokeT(u.pids[0])
            }
        }
        // 同步触控状态：成员集合变化的单元整组重建（合并/拆分），其余只移动。
        function syncErasers() {
            var groups = computeGroups()
            var desired = ({})
            var circles = []
            for (var i = 0; i < groups.length; i++) {
                var key = groups[i].pids.join("-")
                var c = unitCircle(groups[i])
                desired[key] = { merged: groups[i].pids.length > 1,
                                 pids: groups[i].pids, c: c, cid: 0 }
                circles.push(c)
            }
            for (var k in eraserUnits) {
                if (!desired[k]) closeUnit(k, eraserUnits[k], false)
            }
            for (var k2 in desired) {
                if (!eraserUnits[k2]) openUnit(k2, desired[k2])
                else { desired[k2].cid = eraserUnits[k2].cid; moveUnit(k2, desired[k2]) }
            }
            eraserUnits = desired
            unitCircles = circles
        }

        function beginPoint(tp) {
            var id = tp.pointId
            if (lessonsBackend.activeTool === 2) {
                if (eraserPts[id] !== undefined) return
                eraserPts[id] = { x: tp.x, y: tp.y, size: touchEraserSize(tp) }
                syncErasers()
                return
            }
            if (activeIds[id]) return
            activeIds[id] = true
            drawingArea.penDown = true
            drawingArea.lastPt = Qt.point(tp.x, tp.y)
            whiteboardBackend.beginStrokeT(id, 0, lessonsBackend.penColor,
                                           lessonsBackend.penWidth, tp.x, tp.y)
        }
        function movePoint(tp) {
            var id = tp.pointId
            if (lessonsBackend.activeTool === 2) {
                if (eraserPts[id] === undefined) return
                eraserPts[id] = { x: tp.x, y: tp.y, size: touchEraserSize(tp) }
                syncErasers()
                return
            }
            if (!activeIds[id]) return
            drawingArea.lastPt = Qt.point(tp.x, tp.y)
            whiteboardBackend.moveStrokeT(id, tp.x, tp.y)
        }
        function endPoint(tp, cancelled) {
            var id = tp.pointId
            if (eraserPts[id] !== undefined) {
                delete eraserPts[id]
                syncErasers()
                return
            }
            if (!activeIds[id]) return
            delete activeIds[id]
            if (cancelled) whiteboardBackend.cancelStrokeT(id)
            else whiteboardBackend.endStrokeT(id)
            if (Object.keys(activeIds).length === 0) drawingArea.penDown = false
        }
        function flushAll(cancelled) {
            for (var k in eraserUnits) closeUnit(k, eraserUnits[k], cancelled)
            eraserUnits = ({})
            eraserPts = ({})
            unitCircles = []
            for (var k2 in activeIds) {
                if (cancelled) whiteboardBackend.cancelStrokeT(Number(k2))
                else whiteboardBackend.endStrokeT(Number(k2))
            }
            activeIds = ({})
            drawingArea.penDown = false
        }

        onPressed: (touchPoints) => {
            if (!root.visible) return
            if (touchPoints.length > 0) closeMenusOnce()
            for (var i = 0; i < touchPoints.length; i++) {
                var tp = touchPoints[i]
                if (tp.pressed) beginPoint(tp)
            }
        }
        onUpdated: (touchPoints) => {
            for (var i = 0; i < touchPoints.length; i++) {
                var tp = touchPoints[i]
                if (tp.pressed) movePoint(tp)
            }
        }
        onReleased: (touchPoints) => {
            for (var i = 0; i < touchPoints.length; i++) endPoint(touchPoints[i], false)
        }
        onCanceled: (touchPoints) => {
            if (touchPoints && touchPoints.length > 0) {
                for (var i = 0; i < touchPoints.length; i++) endPoint(touchPoints[i], true)
            } else {
                flushAll(true)
            }
        }
        // 本区失效时把在画手指收尾，避免后端残留进行中的笔划。
        onEnabledChanged: {
            if (!enabled && activeIds) flushAll(false)
        }
    }

    // 笔↔橡皮都在本区启用范围内，不会触发 onEnabledChanged，故工具切换时显式收尾。
    Connections {
        target: lessonsBackend
        function onActiveToolChanged() { touchDrawArea.flushAll(false) }
    }

    // 选择工具覆盖层（z60）：在绘制区之上、工具栏/菜单之下；点画布请求关闭菜单。
    SelectionOverlay {
        id: selectionOverlay
        anchors.fill: parent
        z: 60
        onCloseMenusRequested: root.dismissAllMenus()
    }

    // 两阶段图形第二阶段的焦点手柄层；非该阶段 visible=false 不拦鼠标。
    FocusHandles {
        id: focusHandles
        objectName: "focusHandlesLayer"
        anchors.fill: parent
        z: 55
    }

    // 课程显示（左上角）；宽度须用 root.width（window 的 contentItem 隐藏时宽度为 0 会布局错乱）。
    Loader {
        id: uiLoader
        objectName: "specialUiLoader"
        source: "LessonsDisplay.qml"
        x: 4
        y: 4
        width: root.width - 8
        height: 54 * lessonsBackend.scaleFactor
        z: 30
        onStatusChanged: {
            if (status === Loader.Ready || status === Loader.Error) {
                root.specialReady()
            }
        }
    }

    // 底部工具栏（仅平板可见）：z1000，在课程条/右键菜单之上、设置蒙层之下。
    Loader {
        id: toolbarLoader
        objectName: "specialToolbarLoader"
        source: "specialmode/SpecialModeToolbar.qml"
        active: settingsBackend.getString("device_type") === "interactive_panel"
        anchors.bottom: parent.bottom
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.bottomMargin: 28
        z: 1000
        onLoaded: {
            item.windowVisible = Qt.binding(function() { return root.visible })
        }
    }

    Connections {
        target: toolbarLoader.item
        function onEraseAllRequested() {
            whiteboardBackend.clearAll()
        }
        function onRequestCloseAllMenus() {
            if (selectionToolbar) selectionToolbar.closeMenus()
        }
        function onDataManagerRequested() {
            root.openDataManager()
        }
    }

    // 数据管理页：资源只在打开时占用 → Loader 按需加载，关闭置空 source 并清后端缓存。
    property bool dataManagerOpen: false
    Loader {
        id: dataManagerLoader
        objectName: "dataManagerLoader"
        anchors.fill: parent
        z: 1010                     // 高于工具栏/浮动工具栏，低于设置对话框
        source: root.dataManagerOpen ? "specialmode/datamanager/DataManagerOverlay.qml" : ""
        onLoaded: {
            item.closeRequested.connect(function() { root.closeDataManager() })
            // 先做后端动作再关闭：同步销毁发信号者会中断后续语句。
            item.pageRequested.connect(function(index) {
                whiteboardBackend.switchToPage(index)
                root.closeDataManager()
            })
            item.historyRequested.connect(function(file) {
                whiteboardBackend.openHistoryPage(file)
                root.closeDataManager()
            })
        }
    }
    function openDataManager() {
        root.dismissAllMenus()
        root.dataManagerOpen = true
    }
    // 推迟卸载：避免在信号处理器里销毁发信号者；同时清后端缓存。
    function closeDataManager() {
        if (!root.dataManagerOpen)
            return
        Qt.callLater(root.unloadDataManager)
    }
    function unloadDataManager() {
        root.dataManagerOpen = false
        whiteboardBackend.clearDataManagerCache()
    }

    // 选中笔迹的浮动工具栏（z1001）：位于底部工具栏之上、设置蒙层之下。
    SelectionToolbar {
        id: selectionToolbar
        z: 1001
    }

    // 点菜单外关闭；z998 低于工具栏，只接左键不挡按钮。
    MouseArea {
        id: menuDismissArea
        objectName: "menuDismissArea"
        anchors.fill: parent
        acceptedButtons: Qt.LeftButton
        z: 998
        enabled: (toolbarLoader.item ? toolbarLoader.item.menusOpen : false)
                 || (selectionToolbar ? selectionToolbar.menusOpen : false)
        onClicked: {
            root.dismissAllMenus()
        }
    }

    signal specialReady()

    Component.onCompleted: {
        root.syncRinuiTheme()
    }

    function dismissAllMenus() {
        var tbi = toolbarLoader.item
        if (tbi && tbi.closeMenus) tbi.closeMenus()
        if (selectionToolbar && selectionToolbar.closeMenus) selectionToolbar.closeMenus()
    }

    // 模式 → RinUI 主题：whiteboard 浅、blackboard 深、normal 随系统。
    function syncRinuiTheme() {
        var dark = lessonsBackend.mode === "whiteboard" ? false
            : lessonsBackend.mode === "blackboard" ? true
            : lessonsBackend.isDarkTheme
        Theme.currentTheme = dark ? Theme.dark : Theme.light
    }

    // 模式切换同时让笔迹画布按新模式重放（黑白/彩色深浅随模式变）。
    Connections {
        target: lessonsBackend
        function onModeChanged() {
            root.syncRinuiTheme()
            whiteboardBackend.setMode(lessonsBackend.mode)
        }
        function onThemeChanged() { root.syncRinuiTheme() }
        // 切到笔/橡皮时清除选择（描边/矩形/浮动工具栏一起消失）。
        function onActiveToolChanged() {
            if (lessonsBackend.activeTool !== 0) {
                whiteboardBackend.clearSelection()
            }
        }
    }

    // 右键菜单（同主程序小组件）：设置 / 退出当前模式。
    RightClickMenu {
        id: widgetMenu
        onSettingsRequested: settingsDialog.openDialog()
    }

    // 右键打开菜单；已打开时再点空白关闭，不再重开。
    MouseArea {
        id: rightClickArea
        anchors.fill: parent
        acceptedButtons: Qt.RightButton
        propagateComposedEvents: true
        z: 999
        property bool pressWhileOpen: false
        onPressed: {
            if (widgetMenu.opened) {
                pressWhileOpen = true
            }
        }
        onClicked: (mouse) => {
            root.dismissAllMenus()
            if (widgetMenu.opened) {
                widgetMenu.close()
            } else if (!pressWhileOpen) {
                widgetMenu.openAt(mouse.x, mouse.y)
            }
            pressWhileOpen = false
        }
    }

    // 设置对话框：模态遮罩在 Overlay 层最上层；打开时禁用 mask，否则被裁剪。
    SettingsDialog {
        id: settingsDialog
    }
}
