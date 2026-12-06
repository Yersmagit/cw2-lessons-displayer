import QtQuick 2.15

// 图形预览（Canvas 自绘）：顶点公式与 Python _figure_unit_polygon / _figure_aspect 对应。
// 立体小图统一按投影绘制，被遮挡棱用点状虚线。
Canvas {
    id: root
    property string kind: ""
    property color lineColor: "#000000"
    property real lineWidth: 2
    property real ellipsePlump: 0.78    // 半短轴 / 半长轴
    property bool ellipseDashed: false
    // 测画方式："iso" 正等测 / "oblique" 斜二测（仅圆柱、圆锥、圆台生效）。
    property string projMode: "iso"
    // 五角星内圈/外圈半径比 = cos72°/cos36° ≈ 0.38197（与 Python 侧同值）
    readonly property real starInnerRatio: 0.3819660112501051
    // 正多边形/正星形"等边"所需的辅助矩形长宽比（= Python _figure_aspect 镜像）。
    // 菜单格子非等比，loopPoints 先取格内最大等比子框再映射，避免图形被拉伸。
    readonly property var regularAspect: ({
        "tri": 2.0 / Math.sqrt(3.0),
        "rtri": 1.0,
        "rect": 1.0,
        "pent": 1.0514622242382672,
        "hex": 2.0 / Math.sqrt(3.0),
        "oct": 1.0,
        "star": 1.0514622242382672
    })

    onKindChanged: requestPaint()
    onLineColorChanged: requestPaint()
    onLineWidthChanged: requestPaint()
    onProjModeChanged: requestPaint()
    onEllipsePlumpChanged: requestPaint()
    onEllipseDashedChanged: requestPaint()
    onWidthChanged: requestPaint()
    onHeightChanged: requestPaint()
    Component.onCompleted: requestPaint()

    function loopPoints(k, x0, y0, x1, y1) {
        var l = Math.min(x0, x1), r = Math.max(x0, x1)
        var t = Math.min(y0, y1), b = Math.max(y0, y1)
        var asp = root.regularAspect[k]
        if (asp !== undefined) {
            var bw = r - l, bh = b - t
            var fw = Math.min(bw, bh * asp)
            var fh = fw / asp
            l = l + (bw - fw) / 2
            t = t + (bh - fh) / 2
            r = l + fw
            b = t + fh
        }
        var cx = (l + r) / 2
        var loop = []
        if (k === "rect") {
            loop = [[l, t], [r, t], [r, b], [l, b]]
        } else if (k === "tri") {
            loop = [[cx, t], [r, b], [l, b]]
        } else {
            var raw = []
            var direct = false
            if (k === "star") {
                var ir = root.starInnerRatio
                for (var s = 0; s < 5; s++) {
                    var a1 = (-90 + 72 * s) * Math.PI / 180
                    raw.push([Math.cos(a1), Math.sin(a1)])
                    var a2 = (-90 + 72 * s + 36) * Math.PI / 180
                    raw.push([Math.cos(a2) * ir, Math.sin(a2) * ir])
                }
            } else if (k === "rtri" || k === "rtri30" || k === "rtri45" || k === "rtri60") {
                // 直角三角：直角顶点在左下；框比例不同即 30°/45°/60°（提示胶囊按 shapeAspects 给框）。
                raw = [[0, 1], [1, 1], [0, 0]]
            } else if (k === "sector" || k === "sector2") {
                // 扇形：圆心左下、半径 = 短边-2px、90°；段数 33 与 Python _sector_figure_points 一致。
                var sd = Math.max(2, Math.min(r - l, b - t) - 2)
                var vx0 = l + 1, vy0 = b - 1
                raw = [[vx0 + sd, vy0]]
                for (var si = 1; si <= 33; si++) {
                    var sa = (-90 * si / 33) * Math.PI / 180
                    raw.push([vx0 + sd * Math.cos(sa), vy0 + sd * Math.sin(sa)])
                }
                raw.push([vx0, vy0])
                direct = true
            } else if (k === "polfree") {
                raw = [[0.2042, 1.0], [0.7538, 1.0], [1.0, 0.5303], [0.0, 0.0], [0.3016, 0.4867]]
            } else {
                var n = (k === "pent") ? 5 : ((k === "oct") ? 8 : 6)
                var startDeg = (k === "pent") ? -90 : ((k === "oct") ? 22.5 : 0)
                for (var i = 0; i < n; i++) {
                    var a = (startDeg + 360 * i / n) * Math.PI / 180
                    raw.push([Math.cos(a), Math.sin(a)])
                }
            }
            if (direct) {
                loop = raw
            } else {
                var m = raw.length
                var mnx = 1e9, mxx = -1e9, mny = 1e9, mxy = -1e9
                for (var q = 0; q < m; q++) {
                    mnx = Math.min(mnx, raw[q][0]); mxx = Math.max(mxx, raw[q][0])
                    mny = Math.min(mny, raw[q][1]); mxy = Math.max(mxy, raw[q][1])
                }
                var scx = (mxx - mnx) > 1e-9 ? (r - l) / (mxx - mnx) : 1
                var scy = (mxy - mny) > 1e-9 ? (b - t) / (mxy - mny) : 1
                for (var j = 0; j < m; j++) {
                    loop.push([l + (raw[j][0] - mnx) * scx, t + (raw[j][1] - mny) * scy])
                }
            }
        }
        loop.push([loop[0][0], loop[0][1]])
        return loop
    }

    // 按弧长手工画虚线（Qt Canvas 的 setLineDash 不可靠）。
    function dashedLoop(ctx, pts, dash, gap) {
        var n = pts.length
        if (n < 2) return
        var lens = []
        var total = 0
        for (var i = 1; i < n; i++) {
            var len = Math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1])
            lens.push(len)
            total += len
        }
        if (total <= 1e-6) return
        function pointAt(s) {
            var acc = 0
            for (var j = 1; j < n; j++) {
                var sj = lens[j - 1]
                if (s <= acc + sj || j === n - 1) {
                    var t = Math.max(0, Math.min(1, (s - acc) / Math.max(1e-9, sj)))
                    return [pts[j - 1][0] + (pts[j][0] - pts[j - 1][0]) * t,
                            pts[j - 1][1] + (pts[j][1] - pts[j - 1][1]) * t]
                }
                acc += sj
            }
            return pts[n - 1]
        }
        ctx.beginPath()
        var pos = 0
        while (pos < total) {
            var end = Math.min(total, pos + dash)
            var a = pointAt(pos)
            var b = pointAt(end)
            ctx.moveTo(a[0], a[1])
            ctx.lineTo(b[0], b[1])
            pos = end + gap
        }
        ctx.stroke()
    }

    // 点状虚线：沿弧长等距画圆点（直径 = 线宽、间距 2.2×线宽）。
    function dottedPolyline(ctx, pts, dotR, spacing) {
        var n = pts.length
        if (n < 2) return
        var lens = []
        var total = 0
        for (var i = 1; i < n; i++) {
            var len = Math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1])
            lens.push(len)
            total += len
        }
        if (total <= 1e-6) return
        function pointAt(s) {
            var acc = 0
            for (var j = 1; j < n; j++) {
                var sj = lens[j - 1]
                if (s <= acc + sj || j === n - 1) {
                    var t = Math.max(0, Math.min(1, (s - acc) / Math.max(1e-9, sj)))
                    return [pts[j - 1][0] + (pts[j][0] - pts[j - 1][0]) * t,
                            pts[j - 1][1] + (pts[j][1] - pts[j - 1][1]) * t]
                }
                acc += sj
            }
            return pts[n - 1]
        }
        ctx.beginPath()
        for (var s = 0; s <= total; s += spacing) {
            var p = pointAt(s)
            ctx.moveTo(p[0] + dotR, p[1])      // 断开子路径，避免圆点被连成线
            ctx.arc(p[0], p[1], dotR, 0, Math.PI * 2)
        }
        ctx.fill()
    }

    onPaint: {
        var ctx = getContext("2d")
        ctx.clearRect(0, 0, width, height)
        if (!root.kind || width < 6 || height < 6) return
        var lw = Math.max(1, root.lineWidth)
        var pad = lw / 2 + 1
        ctx.lineWidth = lw
        ctx.lineJoin = "round"
        ctx.lineCap = "round"
        ctx.strokeStyle = root.lineColor
        if (root.kind === "circle") {
            // 圆：以短边内接（正圆），并画圆心点（与 Python 一致）。
            var cr = Math.max(1, Math.min(width, height) / 2 - pad)
            ctx.beginPath()
            ctx.arc(width / 2, height / 2, cr, 0, Math.PI * 2)
            ctx.stroke()
            ctx.beginPath()
            ctx.arc(width / 2, height / 2, Math.max(1.5, lw / 2), 0, Math.PI * 2)
            ctx.fillStyle = root.lineColor
            ctx.fill()
            return
        }
        if (root.kind === "ellipse" || root.kind === "ellipse2") {
            // 椭圆：a = 短边/2-pad、b = 0.78a；两焦点画成圆点。
            // 轮廓用 128 段折线：Qt Canvas 的 ellipse() 参数含义与 W3C 不符，位置会偏。
            var ea = Math.max(3, Math.min(width, height) / 2 - pad)
            var eb = ea * root.ellipsePlump
            var ec = Math.sqrt(Math.max(0, ea * ea - eb * eb))
            var dotR = Math.max(1.5, lw / 2)
            var seg = 128
            var loopE = []
            for (var i = 0; i <= seg; i++) {
                var t = 2 * Math.PI * i / seg
                loopE.push([width / 2 + ea * Math.cos(t), height / 2 + eb * Math.sin(t)])
            }
            if (root.ellipseDashed) {
                dashedLoop(ctx, loopE, Math.max(2.5, lw * 2), Math.max(1.8, lw * 1.5))
            } else {
                ctx.beginPath()
                ctx.moveTo(loopE[0][0], loopE[0][1])
                for (var k = 1; k < loopE.length; k++) ctx.lineTo(loopE[k][0], loopE[k][1])
                ctx.stroke()
            }
            ctx.beginPath()
            ctx.arc(width / 2 - ec, height / 2, dotR, 0, Math.PI * 2)
            ctx.fillStyle = root.lineColor
            ctx.fill()
            ctx.beginPath()
            ctx.arc(width / 2 + ec, height / 2, dotR, 0, Math.PI * 2)
            ctx.fill()
            return
        }
        if (root.kind === "hyp" || root.kind === "hypas") {
            // 双曲线：实轴水平、渐近线 45°；支线实线、渐近线点状虚线（与后端参数化一致）。
            // kind = "hyp" 完整双曲线 / "hypas" 只画渐近线。
            var hW = width / 2 - pad
            var hH = height / 2 - pad
            var hS = 1.0                                   // 渐近线斜率 b/a
            var hX = Math.min(hW, hH / hS)
            // 顶点取 0.65X：让焦点与支线、支线与渐近线都拉开。
            var hA = Math.max(1.5, hX * 0.65)
            var hB = hA * hS
            var hC = Math.sqrt(hA * hA + hB * hB)
            var hDotR = Math.max(0.8, lw / 2)
            var hSpace = Math.max(3.0, lw * 2.2)
            var cxh = width / 2
            var cyh = height / 2
            var dyh = hB / hA * hX
            ctx.fillStyle = root.lineColor
            dottedPolyline(ctx, [[cxh - hX, cyh - dyh], [cxh + hX, cyh + dyh]], hDotR, hSpace)
            dottedPolyline(ctx, [[cxh - hX, cyh + dyh], [cxh + hX, cyh - dyh]], hDotR, hSpace)
            if (root.kind === "hypas") return
            var hXb = hX
            var hRatio = hXb / hA
            var hT = Math.log(hRatio + Math.sqrt(Math.max(0, hRatio * hRatio - 1)))
            var hN = 24
            for (var hSide = 1; hSide >= -1; hSide -= 2) {
                var hPts = []
                for (var h1 = 0; h1 <= hN; h1++) {
                    var ht1 = hT * (1 - h1 / hN)
                    hPts.push([cxh + hSide * hA * Math.cosh(ht1), cyh + hB * Math.sinh(ht1)])
                }
                for (var h2 = 1; h2 <= hN; h2++) {
                    var ht2 = hT * h2 / hN
                    hPts.push([cxh + hSide * hA * Math.cosh(ht2), cyh - hB * Math.sinh(ht2)])
                }
                ctx.beginPath()
                ctx.moveTo(hPts[0][0], hPts[0][1])
                for (var h3 = 1; h3 < hPts.length; h3++) ctx.lineTo(hPts[h3][0], hPts[h3][1])
                ctx.stroke()
            }
            var hDotFr = Math.max(1.3, lw * 0.6)
            ctx.fillStyle = root.lineColor
            ctx.beginPath()
            ctx.arc(cxh - hC, cyh, hDotFr, 0, Math.PI * 2)
            ctx.fill()
            ctx.beginPath()
            ctx.arc(cxh + hC, cyh, hDotFr, 0, Math.PI * 2)
            ctx.fill()
            return
        }
        if (root.kind === "para") {
            // 抛物线：y^2=4px，曲线画到 x=2p，准线 x=-p（点状虚线），焦点画点。
            var pfW = Math.max(2, width - 2 * pad)
            var pfH = Math.max(2, height - 2 * pad)
            var pp = Math.min(pfW / 3.0, pfH / (4.0 * Math.SQRT2))
            var pvx = (width - 3.0 * pp) / 2.0 + pp
            var pvy = height / 2
            var pM = Math.SQRT2
            var pN = 40
            ctx.beginPath()
            for (var p1 = 0; p1 <= pN; p1++) {
                var pm = -pM + 2 * pM * p1 / pN
                var px = pvx + pp * pm * pm
                var py = pvy + 2 * pp * pm
                if (p1 === 0) ctx.moveTo(px, py)
                else ctx.lineTo(px, py)
            }
            ctx.stroke()
            var pHalf = 2 * Math.SQRT2 * pp
            ctx.fillStyle = root.lineColor
            dottedPolyline(ctx, [[pvx - pp, pvy - pHalf], [pvx - pp, pvy + pHalf]],
                           Math.max(0.8, lw / 2), Math.max(3.0, lw * 2.2))
            ctx.beginPath()
            ctx.arc(pvx + pp, pvy, Math.max(1.3, lw * 0.6), 0, Math.PI * 2)
            ctx.fill()
            return
        }
        if (root.kind === "para2") {
            // 焦准距提示：准线 + 焦准距线段 + 焦点（只画提示要素）。
            var p2r = Math.max(1.3, lw * 0.6)
            var p2y = height / 2
            var p2x = pad
            var p2fx = width - pad - p2r
            ctx.beginPath()
            ctx.moveTo(p2x, p2y)
            ctx.lineTo(p2fx, p2y)
            ctx.stroke()
            ctx.fillStyle = root.lineColor
            dottedPolyline(ctx, [[p2x, pad], [p2x, height - pad]],
                           Math.max(0.8, lw / 2), Math.max(3.0, lw * 2.2))
            ctx.beginPath()
            ctx.arc(p2fx, p2y, p2r, 0, Math.PI * 2)
            ctx.fill()
            return
        }
        if (root.kind === "alignh" || root.kind === "alignv") {
            // 横平竖直吸附：中间细线 + 两端箭头（alignh 左右 / alignv 上下）。
            var aHoriz = root.kind === "alignh"
            var arm = Math.max(2.2, lw * 1.6)
            var cx0 = width / 2, cy0 = height / 2
            var aLen = Math.max(4, (aHoriz ? width : height) - 2 * pad - 2)
            var x0 = aHoriz ? cx0 - aLen / 2 : cx0
            var y0 = aHoriz ? cy0 : cy0 - aLen / 2
            var x1 = aHoriz ? cx0 + aLen / 2 : cx0
            var y1 = aHoriz ? cy0 : cy0 + aLen / 2
            ctx.beginPath()
            ctx.moveTo(x0, y0)
            ctx.lineTo(x1, y1)
            if (aHoriz) {
                ctx.moveTo(x0 + arm, y0 - arm)
                ctx.lineTo(x0, y0)
                ctx.lineTo(x0 + arm, y0 + arm)
                ctx.moveTo(x1 - arm, y1 - arm)
                ctx.lineTo(x1, y1)
                ctx.lineTo(x1 - arm, y1 + arm)
            } else {
                ctx.moveTo(x0 - arm, y0 + arm)
                ctx.lineTo(x0, y0)
                ctx.lineTo(x0 + arm, y0 + arm)
                ctx.moveTo(x1 - arm, y1 - arm)
                ctx.lineTo(x1, y1)
                ctx.lineTo(x1 + arm, y1 - arm)
            }
            ctx.stroke()
            return
        }
        if (root.kind === "pfeq" || root.kind === "pfpara") {
            // 等长/平行吸附：等于号 / 平行标记。
            ctx.beginPath()
            if (root.kind === "pfeq") {
                var eqX0 = pad + 1, eqX1 = width - pad - 1
                ctx.moveTo(eqX0, height * 0.36)
                ctx.lineTo(eqX1, height * 0.36)
                ctx.moveTo(eqX0, height * 0.64)
                ctx.lineTo(eqX1, height * 0.64)
            } else {
                var pTop = pad + 1, pBot = height - pad - 1
                var ds = Math.max(2.0, width * 0.16)
                var pa = width * 0.56, pb = width * 0.84
                ctx.moveTo(pa, pTop)
                ctx.lineTo(pa - ds, pBot)
                ctx.moveTo(pb, pTop)
                ctx.lineTo(pb - ds, pBot)
            }
            ctx.stroke()
            return
        }
        if (root.kind === "triprism") {
            // 三棱柱：斜二测小图，底面为等腰三角形的投影；升维高度 H = U+V（≈底面边长）。
            // 实线/被遮挡棱（点状虚线）拆分与 Python _solid_strokes 一致。
            var kk = 0.5 * Math.cos(Math.PI / 4)
            var asp = 2 / Math.sqrt(3)
            var cV = kk / (asp - kk)
            var aw = Math.max(4, width - 2 * pad)
            var ah = Math.max(4, height - 2 * pad)
            var U = Math.min(aw / (1 + cV), ah / (1 + 2 * cV))
            var V = U * cV
            var pH = U + V
            var left = pad + (aw - (U + V)) / 2
            var top = pad + (ah - (V + pH)) / 2
            var x0 = left + V
            var y0 = top + pH
            var ax = x0 + (U + V) / 2
            var ay = y0
            var b1x = x0 - V
            var b1y = y0 + V
            var b2x = x0 + U
            var b2y = y0 + V
            ctx.beginPath()
            ctx.moveTo(b1x, b1y)
            ctx.lineTo(b2x, b2y)
            ctx.lineTo(b2x, b2y - pH)
            ctx.lineTo(ax, ay - pH)
            ctx.lineTo(b1x, b1y - pH)
            ctx.lineTo(b1x, b1y)
            ctx.stroke()
            ctx.beginPath()
            ctx.moveTo(b1x, b1y - pH)
            ctx.lineTo(b2x, b2y - pH)
            ctx.stroke()
            // 点状虚线 = 被遮挡棱（A→B、A→C、A→A'）。
            var prDotR = Math.max(0.8, lw / 2)
            var prSpace = Math.max(3.0, lw * 2.2)
            ctx.fillStyle = root.lineColor
            dottedPolyline(ctx, [[ax, ay], [b1x, b1y]], prDotR, prSpace)
            dottedPolyline(ctx, [[ax, ay], [b2x, b2y]], prDotR, prSpace)
            dottedPolyline(ctx, [[ax, ay], [ax, ay - pH]], prDotR, prSpace)
            return
        }
        if (root.kind === "tripyramid") {
            // 三棱锥：底面同三棱柱，顶点 = 底面纸面重心上移 H；被遮挡棱为背面顶点三条棱。
            var kkP = 0.5 * Math.cos(Math.PI / 4)
            var aspP = 2 / Math.sqrt(3)
            var cVP = kkP / (aspP - kkP)
            var awP = Math.max(4, width - 2 * pad)
            var ahP = Math.max(4, height - 2 * pad)
            var UP = Math.min(awP / (1 + cVP), ahP / (1 + 2 * cVP))
            var VP = UP * cVP
            var pHP = UP + VP
            var leftP = pad + (awP - (UP + VP)) / 2
            var topP = pad + (ahP - (VP + pHP)) / 2
            var x0P = leftP + VP
            var y0P = topP + pHP
            var axP = x0P + (UP + VP) / 2
            var ayP = y0P
            var b1xP = x0P - VP
            var b1yP = y0P + VP
            var b2xP = x0P + UP
            var b2yP = y0P + VP
            var oXP = (axP + b1xP + b2xP) / 3
            var oYP = (ayP + b1yP + b2yP) / 3 - pHP
            ctx.beginPath()
            ctx.moveTo(b1xP, b1yP)
            ctx.lineTo(b2xP, b2yP)
            ctx.lineTo(oXP, oYP)
            ctx.lineTo(b1xP, b1yP)
            ctx.stroke()
            var tpDotR = Math.max(0.8, lw / 2)
            var tpSpace = Math.max(3.0, lw * 2.2)
            ctx.fillStyle = root.lineColor
            dottedPolyline(ctx, [[axP, ayP], [b1xP, b1yP]], tpDotR, tpSpace)
            dottedPolyline(ctx, [[axP, ayP], [b2xP, b2yP]], tpDotR, tpSpace)
            dottedPolyline(ctx, [[axP, ayP], [oXP, oYP]], tpDotR, tpSpace)
            return
        }
        if (root.kind === "trifrustum") {
            // 三棱台：外层三棱锥虚顶点抬到 2·pH，按 ρ = 0.5 截 → 顶面棱长 = 底边一半。
            // 实/虚拆分与 Python 面可见性一致。
            var kkF = 0.5 * Math.cos(Math.PI / 4)
            var aspF = 2 / Math.sqrt(3)
            var cVF = kkF / (aspF - kkF)
            var awF = Math.max(4, width - 2 * pad)
            var ahF = Math.max(4, height - 2 * pad)
            var UF = Math.min(awF / (1 + cVF), ahF / (1 + 2 * cVF))
            var VF = UF * cVF
            var pHF = UF + VF
            var leftF = pad + (awF - (UF + VF)) / 2
            var topF = pad + (ahF - (VF + pHF)) / 2
            var x0F = leftF + VF
            var y0F = topF + pHF
            var axF = x0F + (UF + VF) / 2
            var ayF = y0F
            var b1xF = x0F - VF
            var b1yF = y0F + VF
            var b2xF = x0F + UF
            var b2yF = y0F + VF
            var oXF = (axF + b1xF + b2xF) / 3
            var oYF = (ayF + b1yF + b2yF) / 3 - 2 * pHF
            var rhoF = 0.5
            var taXF = oXF + rhoF * (axF - oXF)
            var taYF = oYF + rhoF * (ayF - oYF)
            var tbXF = oXF + rhoF * (b1xF - oXF)
            var tbYF = oYF + rhoF * (b1yF - oYF)
            var tcXF = oXF + rhoF * (b2xF - oXF)
            var tcYF = oYF + rhoF * (b2yF - oYF)
            ctx.beginPath()
            ctx.moveTo(b1xF, b1yF)
            ctx.lineTo(b2xF, b2yF)
            ctx.lineTo(tcXF, tcYF)
            ctx.lineTo(taXF, taYF)
            ctx.lineTo(tbXF, tbYF)
            ctx.lineTo(b1xF, b1yF)
            ctx.stroke()
            ctx.beginPath()
            ctx.moveTo(tbXF, tbYF)
            ctx.lineTo(tcXF, tcYF)
            ctx.stroke()
            var frDotR = Math.max(0.8, lw / 2)
            var frSpace = Math.max(3.0, lw * 2.2)
            ctx.fillStyle = root.lineColor
            dottedPolyline(ctx, [[axF, ayF], [b1xF, b1yF]], frDotR, frSpace)
            dottedPolyline(ctx, [[axF, ayF], [b2xF, b2yF]], frDotR, frSpace)
            dottedPolyline(ctx, [[axF, ayF], [taXF, taYF]], frDotR, frSpace)
            return
        }
        if (root.kind === "quadprism") {
            // 四棱柱：底面为正方形投影（V = U·k/(1-k)），升维高度 = 底面边长 → 正方体。
            // 被遮挡棱 = 远处三条（点状虚线）。
            var kk4 = 0.5 * Math.cos(Math.PI / 4)
            var cV4 = kk4 / (1 - kk4)
            var HK4 = 1.0
            var aw4 = Math.max(4, width - 2 * pad)
            var ah4 = Math.max(4, height - 2 * pad)
            var U4 = Math.min(aw4 / (1 + 2 * cV4), ah4 / (cV4 + HK4 * (1 + cV4)))
            var V4 = U4 * cV4
            var pH4 = HK4 * (U4 + V4)
            var left4 = pad + (aw4 - (U4 + 2 * V4)) / 2
            var top4 = pad + (ah4 - (V4 + pH4)) / 2
            var x04 = left4 + V4
            var y04 = top4 + pH4
            var p0x = x04, p0y = y04
            var p1x = x04 + U4 + V4, p1y = y04
            var p2x = x04 + U4, p2y = y04 + V4
            var p3x = x04 - V4, p3y = y04 + V4
            ctx.beginPath()
            ctx.moveTo(p1x, p1y)
            ctx.lineTo(p2x, p2y)
            ctx.lineTo(p3x, p3y)
            ctx.lineTo(p3x, p3y - pH4)
            ctx.lineTo(p0x, p0y - pH4)
            ctx.lineTo(p1x, p1y - pH4)
            ctx.lineTo(p1x, p1y)
            ctx.stroke()
            ctx.beginPath()
            ctx.moveTo(p2x, p2y)
            ctx.lineTo(p2x, p2y - pH4)
            ctx.lineTo(p1x, p1y - pH4)
            ctx.stroke()
            ctx.beginPath()
            ctx.moveTo(p2x, p2y - pH4)
            ctx.lineTo(p3x, p3y - pH4)
            ctx.stroke()
            var p4DotR = Math.max(0.8, lw / 2)
            var p4Space = Math.max(3.0, lw * 2.2)
            ctx.fillStyle = root.lineColor
            dottedPolyline(ctx, [[p0x, p0y], [p1x, p1y]], p4DotR, p4Space)
            dottedPolyline(ctx, [[p0x, p0y], [p3x, p3y]], p4DotR, p4Space)
            dottedPolyline(ctx, [[p0x, p0y], [p0x, p0y - pH4]], p4DotR, p4Space)
            return
        }
        if (root.kind === "quadpyramid") {
            // 四棱锥：底面同四棱柱，顶点 = 底面纸面重心上移 H；被遮挡棱为 p0 的三条棱。
            var kkQ = 0.5 * Math.cos(Math.PI / 4)
            var cVQ = kkQ / (1 - kkQ)
            var HKQ = 1.0
            var awQ = Math.max(4, width - 2 * pad)
            var ahQ = Math.max(4, height - 2 * pad)
            var UQ = Math.min(awQ / (1 + 2 * cVQ), ahQ / (cVQ + HKQ * (1 + cVQ)))
            var VQ = UQ * cVQ
            var pHQ = HKQ * (UQ + VQ)
            var leftQ = pad + (awQ - (UQ + 2 * VQ)) / 2
            var topQ = pad + (ahQ - (VQ + pHQ)) / 2
            var x0Q = leftQ + VQ
            var y0Q = topQ + pHQ
            var q0x = x0Q, q0y = y0Q
            var q1x = x0Q + UQ + VQ, q1y = y0Q
            var q2x = x0Q + UQ, q2y = y0Q + VQ
            var q3x = x0Q - VQ, q3y = y0Q + VQ
            var oXQ = (q0x + q1x + q2x + q3x) / 4
            var oYQ = (q0y + q1y + q2y + q3y) / 4 - pHQ
            ctx.beginPath()
            ctx.moveTo(q1x, q1y)
            ctx.lineTo(q2x, q2y)
            ctx.lineTo(q3x, q3y)
            ctx.lineTo(oXQ, oYQ)
            ctx.lineTo(q1x, q1y)
            ctx.stroke()
            ctx.beginPath()
            ctx.moveTo(q2x, q2y)
            ctx.lineTo(oXQ, oYQ)
            ctx.stroke()
            var qpDotR = Math.max(0.8, lw / 2)
            var qpSpace = Math.max(3.0, lw * 2.2)
            ctx.fillStyle = root.lineColor
            dottedPolyline(ctx, [[q0x, q0y], [q1x, q1y]], qpDotR, qpSpace)
            dottedPolyline(ctx, [[q0x, q0y], [q3x, q3y]], qpDotR, qpSpace)
            dottedPolyline(ctx, [[q0x, q0y], [oXQ, oYQ]], qpDotR, qpSpace)
            return
        }
        if (root.kind === "cylinder") {
            // 圆柱：底面圆投影为椭圆、顶面同形上移 H；两条轮廓竖母线，后段底圈点状虚线。
            // iso 正等测（椭圆长短轴 4:√2）/ oblique 斜二测，只换投影系数。
            var isoM = root.projMode !== "oblique"
            var kkC = 0.5 * Math.cos(Math.PI / 4)
            var isoC = 2.0 * Math.sqrt(2.0) / 3.0     // cosθ
            var isoS = 1.0 / 3.0                      // sinθ
            var UXC = isoM ? isoC : kkC
            var UYC = isoM ? -isoC : 1.0
            var VXC = isoM ? -isoS : -kkC
            var VYC = isoM ? -isoS : 0.0
            var AWX = Math.hypot(UXC, UYC)
            var AWY = Math.hypot(VXC, VYC)
            var awC = Math.max(4, width - 2 * pad)
            var ahC = Math.max(4, height - 2 * pad)
            var HKC = 2.0
            var rC = Math.min(awC / (2 * AWX), ahC / (2 * AWY + HKC))
            var HC = HKC * rC
            var cW = 2 * AWX * rC
            var cH = 2 * AWY * rC
            var cxC = pad + (awC - cW) / 2 + cW / 2
            var cyC = pad + (ahC - (cH + HC)) / 2 + cH / 2 + HC
            var NC = 128
            var ringC = []
            for (var iC = 0; iC <= NC; iC++) {
                var tC = 2 * Math.PI * iC / NC
                var xpC = rC * Math.cos(tC)
                var ypC = rC * Math.sin(tC)
                ringC.push([cxC + UXC * xpC + UYC * ypC, cyC + VXC * xpC + VYC * ypC])
            }
            var stepC = 2 * Math.PI / NC
            // ⚠️ 取模结果须夹回 [0, NC)：JS 的 % 保留负号，索引为负会让 cylArc 死循环。
            var i0C = ((Math.round(Math.atan2(UYC, UXC) / stepC) % NC) + NC) % NC
            var i1C = (i0C + Math.floor(NC / 2)) % NC
            var cylArc = function (i0, i1) {
                var pts = [ringC[i0]]
                var i = i0
                for (var n = 0; n < NC; n++) {
                    if (i === i1) break
                    i = (i + 1) % NC
                    pts.push(ringC[i])
                }
                return pts
            }
            var arcA = cylArc(i0C, i1C)
            var arcB = cylArc(i1C, i0C)
            var tNear = (isoM ? Math.atan2(-1, -1) : Math.atan2(kkC, -1)) % (2 * Math.PI)
            if (tNear < 0) tNear += 2 * Math.PI
            var iNear = ((Math.round(tNear / stepC) % NC) + NC) % NC
            var inArc = function (arc) {
                for (var q = 0; q < arc.length; q++) if (arc[q] === ringC[iNear]) return true
                return false
            }
            var frontC = inArc(arcA) ? arcA : arcB
            var rearC = inArc(arcA) ? arcB : arcA
            ctx.beginPath()
            ctx.moveTo(ringC[0][0], ringC[0][1] - HC)
            for (var jC = 1; jC <= NC; jC++) {
                ctx.lineTo(ringC[jC][0], ringC[jC][1] - HC)
            }
            ctx.stroke()
            ctx.beginPath()
            ctx.moveTo(frontC[0][0], frontC[0][1])
            for (var fC = 1; fC < frontC.length; fC++) {
                ctx.lineTo(frontC[fC][0], frontC[fC][1])
            }
            ctx.stroke()
            ctx.beginPath()
            ctx.moveTo(ringC[i0C][0], ringC[i0C][1])
            ctx.lineTo(ringC[i0C][0], ringC[i0C][1] - HC)
            ctx.moveTo(ringC[i1C][0], ringC[i1C][1])
            ctx.lineTo(ringC[i1C][0], ringC[i1C][1] - HC)
            ctx.stroke()
            var cDotR = Math.max(0.8, lw / 2)
            var cSpace = Math.max(3.0, lw * 2.2)
            ctx.fillStyle = root.lineColor
            dottedPolyline(ctx, rearC, cDotR, cSpace)
            return
        }
        if (root.kind === "cone") {
            // 圆锥：底面同圆柱，顶点高 = 底面圆直径；轮廓母线为顶点到底面椭圆的两条切线。
            // 切点用解析解（M⁻¹·off → θ ∓ α），与 Python 一致。
            var isoN = root.projMode !== "oblique"
            var kkN = 0.5 * Math.cos(Math.PI / 4)
            var isoCN = 2.0 * Math.sqrt(2.0) / 3.0
            var isoSN = 1.0 / 3.0
            var UXN = isoN ? isoCN : kkN
            var UYN = isoN ? -isoCN : 1.0
            var VXN = isoN ? -isoSN : -kkN
            var VYN = isoN ? -isoSN : 0.0
            var AWN = Math.hypot(UXN, UYN)
            var AHN = Math.hypot(VXN, VYN)
            var awN = Math.max(4, width - 2 * pad)
            var ahN = Math.max(4, height - 2 * pad)
            var HKN = 2.0
            var rN = Math.min(awN / (2 * AWN), ahN / (2 * AHN + HKN))
            var HN = HKN * rN
            var wN = 2 * AWN * rN
            var hN = 2 * AHN * rN
            var cxN = pad + (awN - wN) / 2 + wN / 2
            var cyN = pad + (ahN - (hN + HN)) / 2 + hN / 2 + HN
            var NN = 128
            var ringN = []
            for (var iN = 0; iN <= NN; iN++) {
                var tN = 2 * Math.PI * iN / NN
                ringN.push([cxN + (UXN * Math.cos(tN) + UYN * Math.sin(tN)) * rN,
                            cyN + (VXN * Math.cos(tN) + VYN * Math.sin(tN)) * rN])
            }
            var apexN = [cxN, cyN - HN]
            var offXN = 0.0
            var offYN = -HN
            var detN = UXN * VYN - UYN * VXN
            var pxN = (VYN * offXN - UYN * offYN) / detN      // p = M⁻¹·off
            var pyN = (UXN * offYN - VXN * offXN) / detN
            var dN = Math.hypot(pxN, pyN)
            var stepN = 2 * Math.PI / NN
            if (dN <= rN * (1 + 1e-9)) {
                ctx.beginPath()
                ctx.moveTo(ringN[0][0], ringN[0][1])
                for (var iN2 = 1; iN2 <= NN; iN2++) ctx.lineTo(ringN[iN2][0], ringN[iN2][1])
                ctx.stroke()
                return
            }
            var alphN = Math.acos(Math.max(-1, Math.min(1, rN / dN)))
            var thN = Math.atan2(pyN, pxN)
            // ⚠️ 取模结果同样须夹回 [0, NN)（否则死循环）。
            var i0N = ((Math.round((thN - alphN) / stepN) % NN) + NN) % NN
            var i1N = ((Math.round((thN + alphN) / stepN) % NN) + NN) % NN
            var coneArc = function (a0, a1) {
                var pts = [ringN[a0]]
                var q = a0
                for (var n2 = 0; n2 < NN; n2++) {          // 带上限：终点不可达也不死循环
                    if (q === a1) break
                    q = (q + 1) % NN
                    pts.push(ringN[q])
                }
                return pts
            }
            var arcAN = coneArc(i0N, i1N)
            var arcBN = coneArc(i1N, i0N)
            var midAN = arcAN[Math.floor(arcAN.length / 2)]
            var midBN = arcBN[Math.floor(arcBN.length / 2)]
            var dotAN = -((midAN[0] - cxN) * offXN + (midAN[1] - cyN) * offYN)
            var dotBN = -((midBN[0] - cxN) * offXN + (midBN[1] - cyN) * offYN)
            var frontN = dotAN > dotBN ? arcAN : arcBN
            var rearN = dotAN > dotBN ? arcBN : arcAN
            ctx.beginPath()
            ctx.moveTo(frontN[0][0], frontN[0][1])
            for (var fN = 1; fN < frontN.length; fN++) {
                ctx.lineTo(frontN[fN][0], frontN[fN][1])
            }
            ctx.stroke()
            ctx.beginPath()
            ctx.moveTo(apexN[0], apexN[1])
            ctx.lineTo(ringN[i0N][0], ringN[i0N][1])
            ctx.moveTo(apexN[0], apexN[1])
            ctx.lineTo(ringN[i1N][0], ringN[i1N][1])
            ctx.stroke()
            ctx.fillStyle = root.lineColor
            dottedPolyline(ctx, rearN, Math.max(0.8, lw / 2), Math.max(3.0, lw * 2.2))
            return
        }
        if (root.kind === "quadfrustum") {
            // 四棱台：外层四棱锥虚顶点抬到 2·pH，按 ρ = 0.5 截 → 顶面棱长 = 底边一半。
            // 实/虚拆分与 Python 面可见性一致。
            var kkQ = 0.5 * Math.cos(Math.PI / 4)
            var cVQ = kkQ / (1 - kkQ)
            var HKQ = 1.0
            var awQ = Math.max(4, width - 2 * pad)
            var ahQ = Math.max(4, height - 2 * pad)
            var UQ = Math.min(awQ / (1 + 2 * cVQ), ahQ / (cVQ + HKQ * (1 + cVQ)))
            var VQ = UQ * cVQ
            var pHQ = HKQ * (UQ + VQ)
            var leftQ = pad + (awQ - (UQ + 2 * VQ)) / 2
            var topQ = pad + (ahQ - (VQ + pHQ)) / 2
            var x0Q = leftQ + VQ
            var y0Q = topQ + pHQ
            var p0x = x0Q, p0y = y0Q
            var p1x = x0Q + UQ + VQ, p1y = y0Q
            var p2x = x0Q + UQ, p2y = y0Q + VQ
            var p3x = x0Q - VQ, p3y = y0Q + VQ
            var apXQ = x0Q + UQ / 2
            var apYQ = y0Q + VQ / 2 - 2 * pHQ
            var rhoQ = 0.5
            var t0x = apXQ + rhoQ * (p0x - apXQ), t0y = apYQ + rhoQ * (p0y - apYQ)
            var t1x = apXQ + rhoQ * (p1x - apXQ), t1y = apYQ + rhoQ * (p1y - apYQ)
            var t2x = apXQ + rhoQ * (p2x - apXQ), t2y = apYQ + rhoQ * (p2y - apYQ)
            var t3x = apXQ + rhoQ * (p3x - apXQ), t3y = apYQ + rhoQ * (p3y - apYQ)
            ctx.beginPath()
            ctx.moveTo(p1x, p1y)
            ctx.lineTo(p2x, p2y)
            ctx.lineTo(p3x, p3y)
            ctx.lineTo(t3x, t3y)
            ctx.lineTo(t0x, t0y)
            ctx.lineTo(t1x, t1y)
            ctx.lineTo(p1x, p1y)
            ctx.stroke()
            ctx.beginPath()
            ctx.moveTo(p2x, p2y)
            ctx.lineTo(t2x, t2y)
            ctx.lineTo(t1x, t1y)
            ctx.stroke()
            ctx.beginPath()
            ctx.moveTo(t2x, t2y)
            ctx.lineTo(t3x, t3y)                          // 顶面前棱 T2→T3
            ctx.stroke()
            var qfDotR = Math.max(0.8, lw / 2)
            var qfSpace = Math.max(3.0, lw * 2.2)
            ctx.fillStyle = root.lineColor
            dottedPolyline(ctx, [[p0x, p0y], [p1x, p1y]], qfDotR, qfSpace)
            dottedPolyline(ctx, [[p0x, p0y], [p3x, p3y]], qfDotR, qfSpace)
            dottedPolyline(ctx, [[p0x, p0y], [t0x, t0y]], qfDotR, qfSpace)
            return
        }
        if (root.kind === "conefrustum") {
            // 圆台：外层圆锥虚顶点抬到 2·H，按 ρ = 0.5 截 → 顶面半径 = 0.5R。
            // 顶面整圈实线；底面背离顶点段实线、朝向段点状虚线。
            var isoF = root.projMode !== "oblique"
            var kkF2 = 0.5 * Math.cos(Math.PI / 4)
            var isoCF = 2.0 * Math.sqrt(2.0) / 3.0
            var isoSF = 1.0 / 3.0
            var UXF = isoF ? isoCF : kkF2
            var UYF = isoF ? -isoCF : 1.0
            var VXF = isoF ? -isoSF : -kkF2
            var VYF = isoF ? -isoSF : 0.0
            var AWF = Math.hypot(UXF, UYF)
            var ADF = Math.hypot(VXF, VYF)
            var awF2 = Math.max(4, width - 2 * pad)
            var ahF2 = Math.max(4, height - 2 * pad)
            var HKF = 2.0
            var rF = Math.min(awF2 / (2 * AWF), ahF2 / (2 * ADF + HKF))
            var HF = HKF * rF
            var wF = 2 * AWF * rF
            var hF = 2 * ADF * rF
            var cxF = pad + (awF2 - wF) / 2 + wF / 2
            var cyF = pad + (ahF2 - (hF + HF)) / 2 + hF / 2 + HF
            var NF = 128
            var ringF = []
            for (var iF = 0; iF <= NF; iF++) {
                var tF = 2 * Math.PI * iF / NF
                ringF.push([cxF + (UXF * Math.cos(tF) + UYF * Math.sin(tF)) * rF,
                            cyF + (VXF * Math.cos(tF) + VYF * Math.sin(tF)) * rF])
            }
            var apXF = cxF
            var apYF = cyF - 2 * HF
            var rhoCF = 0.5
            var cutF = []
            for (var iF2 = 0; iF2 <= NF; iF2++) {
                cutF.push([apXF + rhoCF * (ringF[iF2][0] - apXF),
                           apYF + rhoCF * (ringF[iF2][1] - apYF)])
            }
            var offXF = 0.0
            var offYF = -2 * HF
            var detF = UXF * VYF - UYF * VXF
            var pxF = (VYF * offXF - UYF * offYF) / detF      // p = M⁻¹·off
            var pyF = (UXF * offYF - VXF * offXF) / detF
            var stepF = 2 * Math.PI / NF
            if (Math.hypot(pxF, pyF) <= rF * (1 + 1e-9)) {
                // 切线不存在（虚顶点落在底面椭圆内部）→ 底面椭圆整圈实线 + 顶面圈虚线
                ctx.beginPath()
                ctx.moveTo(ringF[0][0], ringF[0][1])
                for (var iF3 = 1; iF3 <= NF; iF3++) ctx.lineTo(ringF[iF3][0], ringF[iF3][1])
                ctx.stroke()
                ctx.fillStyle = root.lineColor
                dottedPolyline(ctx, cutF, Math.max(0.8, lw / 2), Math.max(3.0, lw * 2.2))
                return
            }
            var alphF = Math.acos(Math.max(-1, Math.min(1, rF / Math.hypot(pxF, pyF))))
            var thF = Math.atan2(pyF, pxF)
            // ⚠️ 取模结果同样须夹回 [0, NF)（否则死循环）。
            var i0F = ((Math.round((thF - alphF) / stepF) % NF) + NF) % NF
            var i1F = ((Math.round((thF + alphF) / stepF) % NF) + NF) % NF
            var cfArc = function (a0, a1) {
                var pts = [ringF[a0]]
                var q = a0
                for (var n3 = 0; n3 < NF; n3++) {          // 带上限：终点不可达也不死循环
                    if (q === a1) break
                    q = (q + 1) % NF
                    pts.push(ringF[q])
                }
                return pts
            }
            var arcAF = cfArc(i0F, i1F)
            var arcBF = cfArc(i1F, i0F)
            var midAF = arcAF[Math.floor(arcAF.length / 2)]
            var midBF = arcBF[Math.floor(arcBF.length / 2)]
            var dotAF = -((midAF[0] - cxF) * offXF + (midAF[1] - cyF) * offYF)
            var dotBF = -((midBF[0] - cxF) * offXF + (midBF[1] - cyF) * offYF)
            var frontF = dotAF > dotBF ? arcAF : arcBF
            var rearF = dotAF > dotBF ? arcBF : arcAF
            ctx.beginPath()
            ctx.moveTo(cutF[0][0], cutF[0][1])
            for (var jF = 1; jF <= NF; jF++) ctx.lineTo(cutF[jF][0], cutF[jF][1])
            ctx.stroke()
            ctx.beginPath()
            ctx.moveTo(frontF[0][0], frontF[0][1])
            for (var fF = 1; fF < frontF.length; fF++) ctx.lineTo(frontF[fF][0], frontF[fF][1])
            ctx.stroke()
            ctx.beginPath()
            ctx.moveTo(ringF[i0F][0], ringF[i0F][1])
            ctx.lineTo(cutF[i0F][0], cutF[i0F][1])
            ctx.moveTo(ringF[i1F][0], ringF[i1F][1])
            ctx.lineTo(cutF[i1F][0], cutF[i1F][1])
            ctx.stroke()
            ctx.fillStyle = root.lineColor
            dottedPolyline(ctx, rearF, Math.max(0.8, lw / 2), Math.max(3.0, lw * 2.2))
            return
        }
        if (root.kind === "sphere") {
            // 球：轮廓圆 + 两个半径圆的投影椭圆（正等测下分段画实/虚）。
            // 球固定用正等测，与后端 _solid_proj_for("sphere") 一致。
            var isoCSp = 2.0 * Math.sqrt(2.0) / 3.0
            var isoSSp = 1.0 / 3.0
            var awSp = Math.hypot(isoCSp, -isoCSp)
            var ahSp = Math.hypot(-isoSSp, -isoSSp)
            var kkS = ahSp / awSp
            var bwSp = Math.max(4, width - 2 * pad)
            var bhSp = Math.max(4, height - 2 * pad)
            var rSp = Math.min(bwSp, bhSp) / 2
            var cxSp = pad + bwSp / 2
            var cySp = pad + bhSp / 2
            var NSp = 128
            ctx.beginPath()
            for (var iSp = 0; iSp <= NSp; iSp++) {
                var tSp = 2 * Math.PI * iSp / NSp
                var qxSp = cxSp + rSp * Math.cos(tSp)
                var qySp = cySp + rSp * Math.sin(tSp)
                if (iSp === 0) ctx.moveTo(qxSp, qySp)
                else ctx.lineTo(qxSp, qySp)
            }
            ctx.stroke()
            var spHalf = function (ax, ay, t0, t1) {
                var pts = []
                for (var i2 = 0; i2 <= NSp / 2; i2++) {
                    var t2 = t0 + (t1 - t0) * i2 / (NSp / 2)
                    pts.push([cxSp + ax * Math.cos(t2), cySp + ay * Math.sin(t2)])
                }
                return pts
            }
            var eqDown = spHalf(rSp, rSp * kkS, 0, Math.PI)
            var eqUp = spHalf(rSp, rSp * kkS, Math.PI, 2 * Math.PI)
            var vLeft = spHalf(rSp * kkS, rSp, Math.PI / 2, 1.5 * Math.PI)
            var vRight = spHalf(rSp * kkS, rSp, -Math.PI / 2, Math.PI / 2)
            ctx.beginPath()
            ctx.moveTo(eqDown[0][0], eqDown[0][1])
            for (var fE = 1; fE < eqDown.length; fE++) ctx.lineTo(eqDown[fE][0], eqDown[fE][1])
            ctx.moveTo(vLeft[0][0], vLeft[0][1])
            for (var fV = 1; fV < vLeft.length; fV++) ctx.lineTo(vLeft[fV][0], vLeft[fV][1])
            ctx.stroke()
            ctx.fillStyle = root.lineColor
            var spDotR = Math.max(0.8, lw / 2)
            var spSpace = Math.max(3.0, lw * 2.2)
            dottedPolyline(ctx, eqUp, spDotR, spSpace)
            dottedPolyline(ctx, vRight, spDotR, spSpace)
            return
        }
        if (root.kind === "planeaxes" || root.kind === "spaceaxes") {
            // 坐标系：带箭头直线（箭头参数同 LineStylePreview）。
            // planeaxes 平面系；spaceaxes 斜二测空间系（x 左下 45°、y 右、z 上）。
            var _lwA = Math.max(1, root.lineWidth)
            var _hlA = Math.max(6, _lwA * 2.5)
            var _blA = _hlA * Math.cos(Math.PI / 6)
            var _slA = _hlA * Math.sin(Math.PI / 6)
            var _arrowAt = function (tx, ty, ux, uy) {
                // 法向取 n = (-uy, ux)；写成 (uy, ux) 会让斜轴上的两臂落在轴上、箭头消失。
                var _nx = -uy
                var _ny = ux
                ctx.beginPath()
                ctx.moveTo(tx - ux * _blA + _nx * _slA, ty - uy * _blA + _ny * _slA)
                ctx.lineTo(tx, ty)
                ctx.lineTo(tx - ux * _blA - _nx * _slA, ty - uy * _blA - _ny * _slA)
                ctx.stroke()
            }
            var _axis = function (x0, y0, x1, y1) {
                ctx.beginPath()
                ctx.moveTo(x0, y0)
                ctx.lineTo(x1, y1)
                ctx.stroke()
                var _dx = x1 - x0, _dy = y1 - y0
                var _ln = Math.hypot(_dx, _dy)
                if (_ln > 1e-6) _arrowAt(x1, y1, _dx / _ln, _dy / _ln)
            }
            ctx.lineWidth = _lwA
            ctx.lineCap = "round"
            ctx.lineJoin = "round"
            if (root.kind === "planeaxes") {
                var _cxA = width / 2
                var _cyA = height / 2
                var _hxA = (width - 2 * pad) / 2
                var _hyA = (height - 2 * pad) / 2
                _axis(_cxA - _hxA, _cyA, _cxA + _hxA, _cyA)
                _axis(_cxA, _cyA + _hyA, _cxA, _cyA - _hyA)
            } else {
                // 三轴外框（边长 L·(1+√2/4)）在格内居中。
                var _wA = width - 2 * pad
                var _hA = height - 2 * pad
                var _kA = 1 + Math.SQRT2 / 4
                var _LA = Math.min(_wA, _hA) / _kA
                var _sA = _LA * Math.SQRT1_2 / 2
                var _oxA = pad + _sA
                var _oyA = pad + _hA - _sA
                _axis(_oxA, _oyA, _oxA - _sA, _oyA + _sA)
                _axis(_oxA, _oyA, _oxA + _LA, _oyA)
                _axis(_oxA, _oyA, _oxA, _oyA - _LA)
            }
            return
        }
        var loop = loopPoints(root.kind, pad, pad, width - pad, height - pad)
        ctx.beginPath()
        ctx.moveTo(loop[0][0], loop[0][1])
        for (var i = 1; i < loop.length; i++) ctx.lineTo(loop[i][0], loop[i][1])
        ctx.stroke()
    }
}
