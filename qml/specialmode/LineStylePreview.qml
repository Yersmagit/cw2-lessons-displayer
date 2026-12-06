import QtQuick 2.15

// 线型预览（Canvas 自绘）：参数与 Python _draw_shape_line 对应。
// 「形状菜单·线」与「浮动工具栏·线型菜单」共用，避免两处参数漂移。
Canvas {
    id: root
    property string styleId: ""
    property real lineWidth: 3
    property color lineColor: "#000000"

    onStyleIdChanged: requestPaint()
    onLineWidthChanged: requestPaint()
    onLineColorChanged: requestPaint()
    onWidthChanged: requestPaint()
    onHeightChanged: requestPaint()
    Component.onCompleted: requestPaint()

    onPaint: {
        var ctx = getContext("2d")
        ctx.clearRect(0, 0, width, height)
        var lw = Math.max(1, root.lineWidth)
        var sid = root.styleId
        var y = height / 2
        var x0 = lw * 0.5 + 1
        var x1 = width - lw * 0.5 - 1
        if (x1 <= x0) return
        ctx.lineCap = "round"
        ctx.lineJoin = "round"
        ctx.strokeStyle = root.lineColor
        ctx.fillStyle = root.lineColor

        if (sid === "line") {
            ctx.lineWidth = lw
            ctx.beginPath(); ctx.moveTo(x0, y); ctx.lineTo(x1, y); ctx.stroke()
        } else if (sid === "dot") {
            var gap = lw * 2.2
            var n = Math.max(1, Math.floor((x1 - x0) / gap))
            for (var i = 0; i <= n; i++) {
                ctx.beginPath()
                ctx.arc(x0 + i * gap, y, lw / 2, 0, Math.PI * 2)
                ctx.fill()
            }
        } else if (sid === "wave") {
            var amp = lw * 0.5
            var wl = Math.max(10, lw * 4)
            ctx.lineWidth = lw
            ctx.beginPath()
            for (var x = x0; x <= x1; x += 1) {
                var yy = y + Math.sin(2 * Math.PI * (x - x0) / wl) * amp
                if (x === x0) ctx.moveTo(x, yy)
                else ctx.lineTo(x, yy)
            }
            ctx.stroke()
        } else if (sid === "double") {
            var off = Math.max(1.2, lw * 0.5)
            ctx.lineWidth = Math.max(1, lw * 0.45)
            ctx.beginPath(); ctx.moveTo(x0, y - off); ctx.lineTo(x1, y - off); ctx.stroke()
            ctx.beginPath(); ctx.moveTo(x0, y + off); ctx.lineTo(x1, y + off); ctx.stroke()
        } else if (sid === "arrow" || sid === "dblarrow" || sid === "ray") {
            // 箭头/双向箭头/光线：V 形箭头臂长 max(6, 2.5w)、半角 30°（同 Python _draw_arrow_head）。
            ctx.lineWidth = lw
            ctx.beginPath(); ctx.moveTo(x0, y); ctx.lineTo(x1, y); ctx.stroke()
            var hl = Math.max(6, lw * 2.5)
            var bl = hl * Math.cos(Math.PI / 6)
            var sl = hl * Math.sin(Math.PI / 6)
            if (sid === "arrow" || sid === "dblarrow") {
                ctx.beginPath()
                ctx.moveTo(x1 - bl, y - sl); ctx.lineTo(x1, y); ctx.lineTo(x1 - bl, y + sl)
                ctx.stroke()
                if (sid === "dblarrow") {
                    ctx.beginPath()
                    ctx.moveTo(x0 + bl, y - sl); ctx.lineTo(x0, y); ctx.lineTo(x0 + bl, y + sl)
                    ctx.stroke()
                }
            } else {
                // 光线：箭头数 n = max(1, ⌊L/间距⌋)，间距 max(80, 24w)，放在各段中点。
                var step = Math.max(80, lw * 24)
                var nr = Math.max(1, Math.floor((x1 - x0) / step))
                for (var ir = 0; ir < nr; ir++) {
                    var cxr = x0 + (x1 - x0) * (ir + 0.5) / nr
                    ctx.beginPath()
                    ctx.moveTo(cxr - bl, y - sl); ctx.lineTo(cxr, y); ctx.lineTo(cxr - bl, y + sl)
                    ctx.stroke()
                }
            }
        } else if (sid === "hatch") {
            // 剖面线：主线 + 右侧 45° 平行梳齿（屏幕下方）。
            ctx.lineWidth = lw
            ctx.beginPath(); ctx.moveTo(x0, y); ctx.lineTo(x1, y); ctx.stroke()
            var tl = Math.max(4, lw * 2)
            var gapH = Math.max(5, lw * 2.5)
            var nh = Math.max(1, Math.floor((x1 - x0) / gapH))
            var hdx = -Math.SQRT1_2
            var hdy = Math.SQRT1_2
            for (var ih = 0; ih < nh; ih++) {
                var pxh = x0 + (x1 - x0) * (ih + 0.5) / nh
                ctx.beginPath()
                ctx.moveTo(pxh, y); ctx.lineTo(pxh + hdx * tl, y + hdy * tl)
                ctx.stroke()
            }
        } else if (sid === "dashdot") {
            ctx.lineWidth = lw
            var dashLen = lw * 2.2
            var gapD = lw * 3.2
            var cx2 = x0
            while (cx2 < x1) {
                var e2 = Math.min(x1, cx2 + dashLen)
                ctx.beginPath(); ctx.moveTo(cx2, y); ctx.lineTo(e2, y); ctx.stroke()
                var dotC = e2 + gapD + lw / 2
                if (dotC + lw / 2 < x1) {
                    ctx.beginPath(); ctx.arc(dotC, y, lw / 2, 0, Math.PI * 2); ctx.fill()
                }
                cx2 = dotC + lw / 2 + gapD
            }
        } else {
            // 虚线：手动分段（不依赖 setLineDash 语义）
            ctx.lineWidth = lw
            var on = lw * 1.6
            var off2 = lw * 3.6
            var cx = x0
            while (cx < x1) {
                var e = Math.min(x1, cx + on)
                ctx.beginPath(); ctx.moveTo(cx, y); ctx.lineTo(e, y); ctx.stroke()
                cx = e + off2
            }
        }
    }
}
