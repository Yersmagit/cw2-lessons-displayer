import QtQuick 2.15
import RinUI

// 选择工具覆盖层（z60，仅交互智能平板 + 选择工具）：圈选 / 单击选中 / 选中框缩放平移旋转。
// 虚线路径来自后端 selectionLassoPath（与命中判定同一条曲线），蓝色 #1E88E5 与选中框一致。
Item {
    id: root
    objectName: "selectionOverlay"

    signal closeMenusRequested()

    readonly property color selectionBlue: "#1E88E5"
    readonly property real handleR: 10
    readonly property real handleHit: 16    // 命中半宽（视觉圆外扩）
    readonly property real edgeHit: 16      // 拖拽条带厚度，跨内外并避让四角把手
    property bool circling: false

    // 选中全是形状线时额外显示端点手柄（坐标系只给箭头端）；混选返回空 → 传统矩形形态。
    readonly property var lineHandles: whiteboardBackend.selectionLineHandles
    readonly property bool lineMode: lineHandles !== undefined && lineHandles !== null
                                     && lineHandles.length > 0
    property bool _endDrag: false

    property bool active: settingsBackend.getString("device_type") === "interactive_panel"
                         && lessonsBackend.activeTool === 0
    visible: active
    enabled: active
    z: 60

    // 圈选虚线 + 蓝色闭合填充：沿闭合路径每 4px 画一个半径 1px 的圆点；
    // 手绘是因为 Qt 不渲染零长度 dash。路径由后端平滑，与命中判定同一条。
    Canvas {
        id: circleCanvas
        objectName: "lassoCanvas"
        anchors.fill: parent
        visible: root.circling
        property var points: whiteboardBackend.selectionLassoPath
        onPointsChanged: requestPaint()
        function drawDots(ctx, pts) {
            // 所有圆点收进同一条 Path 只 fill 一次，避免逐点 beginPath/fill 卡顿。
            ctx.fillStyle = root.selectionBlue
            ctx.beginPath()
            var n = pts.length
            var dotDist = 0   // 沿路径余距（0,4,8…）
            for (var i = 0; i < n; i++) {
                var x0 = pts[i][0], y0 = pts[i][1]
                var x1 = pts[(i + 1) % n][0], y1 = pts[(i + 1) % n][1]
                var dx = x1 - x0, dy = y1 - y0
                var seg = Math.hypot(dx, dy)
                if (seg < 1e-6) continue
                var ux = dx / seg, uy = dy / seg
                var d = dotDist
                while (d <= seg) {
                    var cx = x0 + ux * d, cy = y0 + uy * d
                    ctx.moveTo(cx + 1, cy)
                    ctx.arc(cx, cy, 1, 0, 2 * Math.PI)
                    d += 4
                }
                dotDist = d - seg
            }
            ctx.fill()
        }
        onPaint: {
            var ctx = getContext("2d")
            ctx.clearRect(0, 0, width, height)
            var pts = points
            if (!pts || pts.length < 3) return
            ctx.beginPath()
            ctx.moveTo(pts[0][0], pts[0][1])
            for (var i = 1; i < pts.length; i++) ctx.lineTo(pts[i][0], pts[i][1])
            ctx.closePath()
            ctx.fillStyle = "rgba(30,136,229,0.15)"
            ctx.fill()
            drawDots(ctx, pts)
        }
    }

    // 全屏圈选/单击区；矩形与把手在其后声明，叠于其上。
    MouseArea {
        id: selArea
        anchors.fill: parent
        acceptedButtons: Qt.LeftButton
        preventStealing: true
        property point pressStart: Qt.point(0, 0)
        property bool circling: false
        property var pts: []

        onPressed: {
            root.closeMenusRequested()
            pressStart = Qt.point(mouse.x, mouse.y)
            circling = false
            root.circling = false
            pts = []
            // 端点命中 → 拖端点；本区全程持有 grab，不受手柄 Repeater 重建影响。
            root.tryBeginEndDrag(Qt.point(mouse.x, mouse.y))
        }
        onPositionChanged: {
            if (root._endDrag) {
                root.endDragTo(Qt.point(mouse.x, mouse.y))
                return
            }
            var d = Math.hypot(mouse.x - pressStart.x, mouse.y - pressStart.y)
            if (d < 4) return
            if (!circling) {
                circling = true
                root.circling = true
                pts = [[pressStart.x, pressStart.y]]
                whiteboardBackend.beginSelection(pts)
            }
            var last = pts[pts.length - 1]
            if (Math.hypot(mouse.x - last[0], mouse.y - last[1]) >= 2) {
                pts.push([mouse.x, mouse.y])
            }
            whiteboardBackend.updateSelection(pts)
        }
        onReleased: {
            if (root._endDrag) {
                root.endEndDrag()
                return
            }
            if (circling) {
                whiteboardBackend.endSelection()
            } else {
                whiteboardBackend.clickSelect(mouse.x, mouse.y)
            }
            circling = false
            root.circling = false
            pts = []
        }
        onCanceled: {
            if (root._endDrag) {
                root.endEndDrag()
                return
            }
            circling = false
            root.circling = false
            pts = []
            whiteboardBackend.cancelSelection()
        }
    }

    // 选中框：2px 蓝边（无填充）+ 四角把手 + 边框拖拽条带。
    Item {
        id: selRectUI
        visible: whiteboardBackend.hasSelection
        x: whiteboardBackend.selectionRect.length >= 4 ? whiteboardBackend.selectionRect[0] : 0
        y: whiteboardBackend.selectionRect.length >= 4 ? whiteboardBackend.selectionRect[1] : 0
        width: whiteboardBackend.selectionRect.length >= 4 ? whiteboardBackend.selectionRect[2] : 0
        height: whiteboardBackend.selectionRect.length >= 4 ? whiteboardBackend.selectionRect[3] : 0
        // persistRot = 本选择累计旋转角（后端，重选归 0）；dragDelta = 拖拽增量。
        property real persistRot: 0
        property real dragDelta: 0
        rotation: persistRot + dragDelta
        transformOrigin: Item.Center

        // 2px 蓝色边框；端点手柄模式下同样显示。
        Rectangle {
            objectName: "selBorder"
            anchors.fill: parent
            color: "transparent"
            border.width: 2
            border.color: root.selectionBlue
        }

        // 内区拖拽 = 平移；按下处命中端点手柄时优先拖端点。
        MouseArea {
            id: innerMoveArea
            objectName: "innerMoveArea"
            anchors.fill: parent
            cursorShape: Qt.SizeAllCursor
            onPressed: (m) => { root.pressMoveOrEnd(mapToItem(root, m.x, m.y)) }
            onPositionChanged: (m) => { root.dragMoveOrEnd(mapToItem(root, m.x, m.y)) }
            onReleased: root.releaseMoveOrEnd()
            onCanceled: root.releaseMoveOrEnd()
        }

        MouseArea {
            id: topEdge
            objectName: "edge_top"
            x: root.handleHit
            y: -root.edgeHit / 2
            width: parent.width - root.handleHit * 2
            height: root.edgeHit
            cursorShape: Qt.SizeVerCursor
            onPressed: (m) => { root.pressMoveOrEnd(mapToItem(root, m.x, m.y)) }
            onPositionChanged: (m) => { root.dragMoveOrEnd(mapToItem(root, m.x, m.y)) }
            onReleased: root.releaseMoveOrEnd()
            onCanceled: root.releaseMoveOrEnd()
        }
        MouseArea {
            id: bottomEdge
            objectName: "edge_bottom"
            x: root.handleHit
            y: parent.height - root.edgeHit / 2
            width: parent.width - root.handleHit * 2
            height: root.edgeHit
            cursorShape: Qt.SizeVerCursor
            onPressed: (m) => { root.pressMoveOrEnd(mapToItem(root, m.x, m.y)) }
            onPositionChanged: (m) => { root.dragMoveOrEnd(mapToItem(root, m.x, m.y)) }
            onReleased: root.releaseMoveOrEnd()
            onCanceled: root.releaseMoveOrEnd()
        }
        MouseArea {
            id: leftEdge
            objectName: "edge_left"
            x: -root.edgeHit / 2
            y: root.handleHit
            width: root.edgeHit
            height: parent.height - root.handleHit * 2
            cursorShape: Qt.SizeHorCursor
            onPressed: (m) => { root.pressMoveOrEnd(mapToItem(root, m.x, m.y)) }
            onPositionChanged: (m) => { root.dragMoveOrEnd(mapToItem(root, m.x, m.y)) }
            onReleased: root.releaseMoveOrEnd()
            onCanceled: root.releaseMoveOrEnd()
        }
        MouseArea {
            id: rightEdge
            objectName: "edge_right"
            x: parent.width - root.edgeHit / 2
            y: root.handleHit
            width: root.edgeHit
            height: parent.height - root.handleHit * 2
            cursorShape: Qt.SizeHorCursor
            onPressed: (m) => { root.pressMoveOrEnd(mapToItem(root, m.x, m.y)) }
            onPositionChanged: (m) => { root.dragMoveOrEnd(mapToItem(root, m.x, m.y)) }
            onReleased: root.releaseMoveOrEnd()
            onCanceled: root.releaseMoveOrEnd()
        }

        // 四角把手：以对角为锚自由比例缩放，靠近等比例线时吸附（蓝虚线提示）；
        // 端点手柄模式下若按在端点上则优先拖端点。
        component CornerHandle: Item {
            id: cornerRoot
            property string corner: "tl"
            property bool endDrag: false
            width: root.handleHit * 2
            height: root.handleHit * 2
            Rectangle {
                anchors.centerIn: parent
                width: root.handleR * 2
                height: root.handleR * 2
                radius: root.handleR
                color: "white"
                border.width: 1
                border.color: "black"
            }
            MouseArea {
                anchors.fill: parent
                cursorShape: Qt.SizeFDiagCursor
                onPressed: (m) => {
                    var g = mapToItem(root, m.x, m.y)
                    cornerRoot.endDrag = root.tryBeginEndDrag(g)
                    if (!cornerRoot.endDrag) root.beginScale(cornerRoot.corner)
                }
                onPositionChanged: (m) => {
                    var g = mapToItem(root, m.x, m.y)
                    if (cornerRoot.endDrag) root.endDragTo(g)
                    else root.scaleTo(g)
                }
                onReleased: {
                    if (cornerRoot.endDrag) { cornerRoot.endDrag = false; root.endEndDrag() }
                    else root.endScale()
                }
                onCanceled: {
                    if (cornerRoot.endDrag) { cornerRoot.endDrag = false; root.endEndDrag() }
                    else root.endScale()
                }
                objectName: "cornerHandle_" + cornerRoot.corner
            }
        }
        CornerHandle { corner: "tl"; x: -root.handleHit; y: -root.handleHit }
        CornerHandle { corner: "tr"; x: parent.width - root.handleHit; y: -root.handleHit }
        CornerHandle { corner: "br"; x: parent.width - root.handleHit; y: parent.height - root.handleHit }
        CornerHandle { corner: "bl"; x: -root.handleHit; y: parent.height - root.handleHit }

        // 旋转把手：顶边中点上方，比四角圆稍大；半透明黑底 + 白边框。
        Item {
            id: rotateHandle
            objectName: "rotateHandle"
            readonly property real hitR: 15
            readonly property real visR: 13
            x: parent.width / 2 - hitR
            y: -hitR * 2 - 8
            width: hitR * 2
            height: hitR * 2

            Rectangle {
                anchors.centerIn: parent
                width: rotateHandle.visR * 2
                height: rotateHandle.visR * 2
                radius: rotateHandle.visR
                color: "#99000000"            // 黑 60%
                border.width: 1
                border.color: "#BFFFFFFF"      // 白 75%
            }
            Icon {
                anchors.centerIn: parent
                anchors.verticalCenterOffset: 1
                name: "ic_fluent_arrow_rotate_clockwise_20_regular"
                size: 20
                color: "#FFFFFF"
            }
            MouseArea {
                anchors.fill: parent
                cursorShape: Qt.SizeAllCursor
                onPressed: (m) => root.startRotate(mapToItem(root, m.x, m.y))
                onPositionChanged: (m) => root.rotateDrag(mapToItem(root, m.x, m.y))
                onReleased: root.stopRotate()
                onCanceled: root.stopRotate()
            }
        }
    }

    // 端点手柄层：绝对画布坐标，旋转后自动跟随几何；旋转拖拽中隐藏以免位置不一致。
    Item {
        id: lineHandlesUI
        objectName: "lineHandlesUI"
        anchors.fill: parent
        visible: root.active && root.lineMode && selRectUI.dragDelta === 0

        component EndHandle: Item {
            id: endHandle
            objectName: "endHandle"
            property int sid: 0
            property int which: 0      // 0=起点 1=终点
            property real hx: 0
            property real hy: 0
            readonly property real visR: 9
            readonly property real hitR: 16
            x: hx - hitR
            y: hy - hitR
            width: hitR * 2
            height: hitR * 2
            Rectangle {
                anchors.centerIn: parent
                width: endHandle.visR * 2
                height: endHandle.visR * 2
                radius: endHandle.visR
                color: "white"
                border.width: 1
                border.color: "black"
            }
            // 手柄纯视觉，不挂接收事件的 MouseArea：该 Item 会被 Repeater 重建，
            // 拖拽中销毁会丢 grab；命中与拖拽统一由稳定的 selArea/innerMoveArea 分发。
            MouseArea {
                anchors.fill: parent
                acceptedButtons: Qt.NoButton
                hoverEnabled: true
                cursorShape: Qt.SizeAllCursor
            }
        }

        Repeater {
            model: root.lineHandles
            delegate: Item {
                required property var modelData
                // 坐标系端点手柄由后端 has0/has1 决定（空间系原点端不给）。
                EndHandle {
                    sid: modelData.id
                    which: 0
                    hx: modelData.x0
                    hy: modelData.y0
                    visible: modelData.has0 !== false
                }
                EndHandle {
                    sid: modelData.id
                    which: 1
                    hx: modelData.x1
                    hy: modelData.y1
                    visible: modelData.has1 !== false
                }
            }
        }
    }

    // 拖拽逻辑：每次事件基于后端当前矩形做增量映射，不累积误差；一次拖拽合并为一次撤销。
    // _dragState: {mode:"move", ...} | {mode:"scale", ...}
    property var _dragState: null

    function _readRect() {
        var r = whiteboardBackend.selectionRect
        return (r && r.length >= 4) ? r : null
    }

    function beginMove(gp) {
        var r = _readRect()
        if (!r) return
        _dragState = { mode: "move",
                       startRect: [r[0], r[1], r[2], r[3]],
                       gStart: Qt.point(gp.x, gp.y) }
        whiteboardBackend.beginModify()
    }
    function moveTo(gp) {
        if (!_dragState || _dragState.mode !== "move") return
        var sr = _dragState.startRect
        var dx = gp.x - _dragState.gStart.x
        var dy = gp.y - _dragState.gStart.y
        var nl = Math.max(0, Math.min(root.width - sr[2], sr[0] + dx))
        var nt = Math.max(0, Math.min(root.height - sr[3], sr[1] + dy))
        whiteboardBackend.applyTransform(nl, nt, sr[2], sr[3])
    }
    function endMove() {
        whiteboardBackend.endModify()
        _dragState = null
    }

    // 端点拖拽：一次按下→松开 = 一次 modify（后端做快照并压 undo）；命中检测在后端（半径 16）。
    // 坐标系只能拖箭头端，且只能沿原轴方向、不越过原点（后端约束）。
    function tryBeginEndDrag(gp) {
        if (!root.active || !root.lineMode) return false
        var h = whiteboardBackend.hitLineEndpoint(gp.x, gp.y)
        if (!h || h.length !== 2) return false
        _endDrag = true
        whiteboardBackend.beginLineHandle(h[0], h[1])
        return true
    }
    // 统一分发：先试端点手柄，否则平移（内区/边框/四角共用）。
    function pressMoveOrEnd(gp) {
        if (!root.tryBeginEndDrag(gp)) root.beginMove(gp)
    }
    function dragMoveOrEnd(gp) {
        if (root._endDrag) root.endDragTo(gp)
        else root.moveTo(gp)
    }
    function releaseMoveOrEnd() {
        if (root._endDrag) root.endEndDrag()
        else root.endMove()
    }
    function endDragTo(gp) {
        if (!_endDrag) return
        whiteboardBackend.dragLineHandle(gp.x, gp.y)
    }
    function endEndDrag() {
        if (!_endDrag) return
        _endDrag = false
        whiteboardBackend.endLineHandle()
    }

    // 缩放：锚定对角，各轴独立跟随鼠标（自由比例，最小尺寸 8）。
    function beginScale(corner) {
        var r = _readRect()
        if (!r) return
        whiteboardBackend.clearScaleAspectGuide()
        // 旋转态缩放交给后端在旋转参考系处理。
        if (Math.abs(Number(whiteboardBackend.selectionRotation) || 0) > 0.01) {
            _dragState = { mode: "rscale", corner: corner }
            whiteboardBackend.beginRotatedScale(corner)
            return
        }
        _dragState = { mode: "scale", corner: corner,
                       startRect: [r[0], r[1], r[2], r[3]] }
        // 锚点 = 对角：左右按角选左右缘，上下按角选上下缘。
        _dragState.anchorX = (corner === "tl" || corner === "bl") ? r[0] + r[2] : r[0]
        _dragState.anchorY = (corner === "tl" || corner === "tr") ? r[1] + r[3] : r[1]
        whiteboardBackend.beginModify()
    }
    function scaleTo(gp) {
        if (!_dragState) return
        if (_dragState.mode === "rscale") {
            whiteboardBackend.rotatedScaleTo(gp.x, gp.y)
            return
        }
        if (_dragState.mode !== "scale") return
        // 靠近等比例吸附线时，被拖角吸到线上。
        var sr0 = _dragState.startRect
        var sp = whiteboardBackend.snapScaleAspect(gp.x, gp.y, _dragState.corner,
                                                   sr0[0], sr0[1], sr0[2], sr0[3])
        var mx = (sp && sp.length >= 2) ? sp[0] : gp.x
        var my = (sp && sp.length >= 2) ? sp[1] : gp.y
        var ax = _dragState.anchorX
        var ay = _dragState.anchorY
        var sx = (_dragState.corner === "tl" || _dragState.corner === "bl") ? -1 : 1
        var sy = (_dragState.corner === "tl" || _dragState.corner === "tr") ? -1 : 1
        var minSize = 8
        var nw = Math.max(Math.abs(mx - ax), minSize)
        var nh = Math.max(Math.abs(my - ay), minSize)
        var nl = sx < 0 ? ax - nw : ax
        var nt = sy < 0 ? ay - nh : ay
        nl = Math.max(0, Math.min(root.width - nw, nl))
        nt = Math.max(0, Math.min(root.height - nh, nt))
        whiteboardBackend.applyTransform(nl, nt, nw, nh)
    }
    function endScale() {
        if (_dragState && _dragState.mode === "rscale")
            whiteboardBackend.endRotatedScale()
        else
            whiteboardBackend.endModify()
        whiteboardBackend.clearScaleAspectGuide()   // 收起等比例虚线
        _dragState = null
    }

    // 旋转：以选中矩形几何中心为轴，鼠标角度增量驱动；松手后端提交并把角度并入选择姿态
    // （框保持旋转、不重包围），直到下次重选归零；一次拖拽合并为一次撤销。
    // _rotDrag: {cx, cy, startAngle}
    property var _rotDrag: null

    // 从后端同步姿态角（重选/清除归 0）；拖拽中叠加 dragDelta。
    function syncRot() {
        selRectUI.dragDelta = 0
        selRectUI.persistRot = whiteboardBackend.hasSelection
            ? (Number(whiteboardBackend.selectionRotation) || 0)
            : 0
    }

    function startRotate(gp) {
        var r = _readRect()
        if (!r || r[2] <= 0 || r[3] <= 0) return
        var cx = r[0] + r[2] / 2
        var cy = r[1] + r[3] / 2
        _rotDrag = { cx: cx, cy: cy,
                     start: Math.atan2(gp.y - cy, gp.x - cx) * 180 / Math.PI }
        whiteboardBackend.beginRotate()
    }
    function rotateDrag(gp) {
        if (!_rotDrag) return
        var a = Math.atan2(gp.y - _rotDrag.cy, gp.x - _rotDrag.cx) * 180 / Math.PI
        var d = a - _rotDrag.start
        if (d > 180) d -= 360
        else if (d < -180) d += 360
        selRectUI.dragDelta = d
        whiteboardBackend.rotatePreview(d)
    }
    function stopRotate() {
        if (!_rotDrag) return
        _rotDrag = null
        whiteboardBackend.endRotate()
        syncRot()
    }

    Connections {
        target: whiteboardBackend
        function onSelectionChanged() { root.syncRot() }
    }
    Component.onCompleted: syncRot()
}
