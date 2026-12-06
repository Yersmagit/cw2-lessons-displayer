import QtQuick 2.15

// 等边吸附提示：虚线胶囊 + 左侧小图形 + 名称，显示在鼠标上方。
// 虚线边框按周长参数化自绘（Rectangle 边框画不了虚线）。
Item {
    id: root
    objectName: "snapHint"

    property string shapeKind: ""
    property string label: ""
    property real shapesAspect: 1.0      // 该图形"等边"时的辅助矩形长宽比（w/h）
    property bool lightMode: true
    property bool showIcon: true
    readonly property color lineColor: "#1E88E5"     // 与选中蓝边一致（SELECTION_BLUE）
    readonly property color fg: lightMode ? "#E6000000" : "#E6FFFFFF"
    readonly property color bg: lightMode ? "#F2FFFFFF" : "#F20A0A0A"
    readonly property int padX: 10
    readonly property int gap: 7
    // 提示小图形高：椭圆/双曲线/抛物线稍大（胶囊高固定 26，不影响布局）。
    readonly property bool isBigIcon: root.shapeKind === "ellipse"
                                      || root.shapeKind === "ellipse2"
                                      || root.shapeKind === "hyp"
                                      || root.shapeKind === "hypas"
                                      || root.shapeKind === "para"
                                      || root.shapeKind === "para2"
    readonly property int iconH: root.isBigIcon ? 20 : 16
    readonly property int radius: height / 2
    readonly property int dashLen: 4
    readonly property int gapLen: 3

    // 宽按内容算；最小宽度防离屏/缺字体时量不出 CJK 宽度。无图标时内边距更小且不留图标位。
    readonly property int padXNoIcon: 8
    width: root.showIcon
           ? Math.max(64, padX * 2 + iconW + gap + labelText.implicitWidth)
           : Math.max(18, padXNoIcon * 2 + labelText.implicitWidth)
    height: 26

    // 小图形宽 = 高 × 等边长宽比；超过最大宽 22 时改按宽反算高（30° 三角不撑长胶囊）。
    readonly property int maxIconW: 22
    readonly property real iconWfull: Math.max(10, Math.round(root.iconH * root.shapesAspect))
    readonly property real iconW: Math.min(root.maxIconW, root.iconWfull)
    readonly property real iconHUsed: (root.shapesAspect > 1e-6 && root.iconWfull > root.maxIconW)
                                      ? root.iconW / root.shapesAspect : root.iconH

    Rectangle {
        anchors.fill: parent
        radius: root.radius
        color: root.bg
    }

    Canvas {
        id: borderCanvas
        anchors.fill: parent
        onPaint: {
            var ctx = getContext("2d")
            ctx.clearRect(0, 0, width, height)
            var w = width, h = height, r = root.radius
            var inset = 0.5
            var l = inset, t = inset, rr = w - inset, bb = h - inset
            var rad = Math.min(r, (bb - t) / 2, (rr - l) / 2)
            var straights = [[l + rad, t, rr - rad, t],
                             [rr, t + rad, rr, bb - rad],
                             [rr - rad, bb, l + rad, bb],
                             [l, bb - rad, l, t + rad]]
            var arcs = [[rr - rad, t + rad, rad, -90, 0],
                        [rr - rad, bb - rad, rad, 0, 90],
                        [l + rad, bb - rad, rad, 90, 180],
                        [l + rad, t + rad, rad, 180, 270]]
            var segs = []
            var total = 0
            for (var i = 0; i < 4; i++) {
                var s = straights[i]
                var len = Math.hypot(s[2] - s[0], s[3] - s[1])
                segs.push({kind: "line", x0: s[0], y0: s[1], x1: s[2], y1: s[3], len: len})
                total += len
                var a = arcs[i]
                var alen = Math.PI / 2 * a[2]
                segs.push({kind: "arc", cx: a[0], cy: a[1], r: a[2], a0: a[3], a1: a[4], len: alen})
                total += alen
            }
            ctx.lineWidth = 1
            ctx.lineCap = "butt"
            ctx.strokeStyle = root.lineColor
            var pos = 0
            while (pos < total) {
                var end = Math.min(total, pos + root.dashLen)
                var p0 = pointAt(segs, pos)
                var p1 = pointAt(segs, end)
                ctx.beginPath()
                ctx.moveTo(p0[0], p0[1])
                ctx.lineTo(p1[0], p1[1])
                ctx.stroke()
                pos = end + root.gapLen
            }
        }
        function pointAt(segs, s) {
            var acc = 0
            for (var i = 0; i < segs.length; i++) {
                var sg = segs[i]
                if (s <= acc + sg.len || i === segs.length - 1) {
                    var t = Math.max(0, Math.min(1, (s - acc) / Math.max(1e-6, sg.len)))
                    if (sg.kind === "line")
                        return [sg.x0 + (sg.x1 - sg.x0) * t, sg.y0 + (sg.y1 - sg.y0) * t]
                    var ang = (sg.a0 + (sg.a1 - sg.a0) * t) * Math.PI / 180
                    return [sg.cx + sg.r * Math.cos(ang), sg.cy + sg.r * Math.sin(ang)]
                }
                acc += sg.len
            }
            return [0, 0]
        }
    }

    // 左侧小图形（与图形菜单同一套顶点公式；showIcon=false 时不画不占宽）。
    ShapeIconPreview {
        id: icon
        objectName: "hintIcon"
        visible: root.showIcon
        anchors.left: parent.left
        anchors.leftMargin: root.padX
        anchors.verticalCenter: parent.verticalCenter
        width: root.showIcon ? root.iconW : 0
        height: root.showIcon ? root.iconHUsed : 0
        kind: root.showIcon ? root.shapeKind : ""
        lineWidth: 1.4
        lineColor: root.fg
        // 椭圆：更饱满 0.88 + 虚线轮廓（与胶囊虚线边框同风格）。
        ellipsePlump: (root.shapeKind === "ellipse" || root.shapeKind === "ellipse2") ? 0.88 : 0.78
        ellipseDashed: root.shapeKind === "ellipse" || root.shapeKind === "ellipse2"
    }

    Text {
        id: labelText
        objectName: "hintLabel"
        anchors.left: root.showIcon ? icon.right : parent.left
        anchors.leftMargin: root.showIcon ? root.gap : root.padXNoIcon
        anchors.verticalCenter: parent.verticalCenter
        text: root.label
        color: root.fg
        font.family: Qt.application.font.family
        font.pixelSize: 12
    }
}
