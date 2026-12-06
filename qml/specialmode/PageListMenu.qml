import QtQuick 2.15
import QtQuick.Window 2.15
import Qt5Compat.GraphicalEffects
import RinUI
// CircleToolButton 原名 ToolButton，会与 RinUI 的 ToolButton 冲突，故改名。

// 页面列表菜单（点击页码指示器弹出）：每行 = 当前页胶囊条 + 页码 + 缩略图 + 删除按钮。
// 底部「新建页面」；高度自适应最多 640px，页数多时 ListView 滚动懒加载缩略图。
Item {
    id: root
    objectName: "pageListMenu"

    // reloadTick 并入缩略图 URL 破 QML 缓存：打开菜单、thumbsChanged、删页时递增。
    // 删页靠 reloadTick 兜底（索引重排会让 URL 命中旧缓存），列表仍走 ListModel 增量更新。
    property int reloadTick: 0
    onVisibleChanged: {
        if (visible) {
            reloadTick++
            syncPages()
        }
    }
    Connections {
        target: whiteboardBackend
        function onThumbsChanged() {
            reloadTick++
        }
        function onPageAdded() {
            pageModel.append({})
        }
        function onPageRemoved(index) {
            if (index >= 0 && index < pageModel.count) pageModel.remove(index)
            // 索引重排后 URL 会撞旧缓存，递增 reloadTick 强制重请求
            root.reloadTick++
        }
    }

    readonly property bool lightMode: lessonsBackend.mode === "whiteboard"
    readonly property color fg: lightMode ? "#E6000000" : "#E6FFFFFF"
    readonly property color capsuleColor: lightMode ? "#BBFFFFFF" : "#BB0A0A0A"
    readonly property color capsuleBorder: "#33FFFFFF"
    readonly property int capsuleRadius: 16

    readonly property color barColor: lightMode ? "#FF000000" : "#FFFFFFFF"

    // 行布局（坐标从行左边缘起）
    readonly property real barW: 3      // 3px，圆角 ≥ 宽/2 即胶囊
    readonly property real barGap: 9    // 与页码间距（numLeft 合计仍为 12）
    readonly property real numW: 40
    readonly property real gap: 8
    readonly property real thumbH: 96
    readonly property real rowPad: 12
    readonly property real rowH: thumbH + rowPad * 2
    readonly property real thumbW: Math.max(40, Math.round(whiteboardBackend.canvasAspect * thumbH))
    readonly property real delW: 56
    readonly property real pad: 12
    readonly property real spacing: 6
    readonly property real newH: 44
    readonly property real newGap: 8
    readonly property real numLeft: barW + barGap
    readonly property real thumbLeft: numLeft + numW + gap
    readonly property real delLeft: thumbLeft + thumbW + gap
    readonly property real contentW: delLeft + delW
    readonly property real contentH: whiteboardBackend.pageCount * rowH
                                     + (whiteboardBackend.pageCount - 1) * spacing

    // 高度 = 列表 + 新建区 + 内边距，上限 640 或屏幕可用高。
    // root.Window 离屏时可能是 height=0 的非 null Window，须判 height>0，否则高度被夹成 0。
    readonly property real winH: (root.Window && root.Window.height > 0) ? root.Window.height : 800
    readonly property real availH: winH - 120
    readonly property real menuH: Math.max(0, Math.min(contentH + newH + newGap + pad * 2, 640, availH))

    width: pad * 2 + contentW
    height: menuH

    DropShadow {
        anchors.fill: parent
        source: menuBgRect
        radius: 20
        samples: 40
        color: "#22000000"
        transparentBorder: true
    }
    Rectangle {
        id: menuBgRect
        anchors.fill: parent
        radius: root.capsuleRadius
        color: root.capsuleColor
        border.width: 1
        border.color: root.capsuleBorder
    }

    // 必须用 ListModel 增量同步：int model 变化会重建 delegate、contentY 归零。
    ListModel {
        id: pageModel
    }
    function syncPages() {
        pageModel.clear()
        for (var i = 0; i < whiteboardBackend.pageCount; i++) {
            pageModel.append({})
        }
    }
    Component.onCompleted: syncPages()

    // 缩略图由 ImageProvider 惰性生成，ListView 只实例化可见行
    ListView {
        id: list
        objectName: "pageList"
        x: root.pad
        y: root.pad
        width: parent.width - root.pad * 2
        height: Math.max(0, parent.height - root.pad * 2 - root.newH - root.newGap)
        model: pageModel
        spacing: root.spacing
        clip: true
        // 禁越界回弹：回弹动画会覆盖程序化设置的 contentY（新建后滚不到底）
        boundsBehavior: Flickable.StopAtBounds

        delegate: Rectangle {
            id: row
            width: list.width
            height: root.rowH
            radius: 12
            // 当前页高亮
            color: index === whiteboardBackend.currentPage
                   ? (root.lightMode ? "#14000000" : "#22FFFFFF") : "transparent"

            Rectangle {
                visible: index === whiteboardBackend.currentPage
                x: 0
                anchors.verticalCenter: parent.verticalCenter
                width: root.barW
                height: root.thumbH
                radius: 2
                color: root.barColor
            }

            Text {
                x: root.numLeft
                width: root.numW
                anchors.verticalCenter: parent.verticalCenter
                text: index + 1
                color: root.fg
                horizontalAlignment: Text.AlignHCenter
                font.family: Qt.application.font.family
                font.pixelSize: index === whiteboardBackend.currentPage ? 15 : 13
                font.bold: index === whiteboardBackend.currentPage
            }

            // 声明在删除按钮之前 → 删除按钮在上层优先
            MouseArea {
                anchors.fill: parent
                onClicked: {
                    whiteboardBackend.switchToPage(index)
                    root.visible = false
                }
            }

            // 浅色底：透明画布的笔迹在两种模式下都可见
            Rectangle {
                x: root.thumbLeft
                y: root.rowPad
                width: root.thumbW
                height: root.thumbH
                radius: 8
                color: root.lightMode ? "#0D000000" : "#14FFFFFF"
            }
            // 宽按画板比例；thumbVersion 变化时重新请求
            Image {
                x: root.thumbLeft
                y: root.rowPad
                width: root.thumbW
                height: root.thumbH
                source: "image://whiteboard/thumb?page=" + index + "&v=" + whiteboardBackend.thumbVersion
                         + "&o=" + root.reloadTick
                fillMode: Image.PreserveAspectFit
                cache: true   // 复用缓存；reloadTick/thumbsChanged 变 URL 强制重请求
            }

            CircleToolButton {
                x: root.delLeft
                anchors.verticalCenter: parent.verticalCenter
                label: "删除"
                iconName: "ic_fluent_delete_20_regular"
                fg: root.fg
                bgHover: root.lightMode ? "#0A000000" : "#20FFFFFF"
                bgPressed: root.lightMode ? "#10000000" : "#28FFFFFF"
                btnSize: 48
                iconSize: 18
                fontSize: 10
                onClicked: {
                    whiteboardBackend.deletePage(index)
                }
            }
        }
    }

    // 新建按钮：悬停/按下才显示轮廓；canAddPage=false（≥10 页）时半透明禁用
    Rectangle {
        id: newBtn
        objectName: "pageNewBtn"
        x: root.pad
        y: root.pad + list.height + root.newGap
        width: parent.width - root.pad * 2
        height: root.newH
        radius: root.newH / 2
        opacity: whiteboardBackend.canAddPage ? 1.0 : 0.4
        Behavior on opacity { NumberAnimation { duration: 120 } }
        color: whiteboardBackend.canAddPage && (nbMa.containsMouse || nbMa.pressed)
               ? (root.lightMode ? "#0A000000" : "#20FFFFFF") : "transparent"
        border.width: whiteboardBackend.canAddPage && (nbMa.containsMouse || nbMa.pressed) ? 1 : 0
        border.color: root.capsuleBorder
        Behavior on color { ColorAnimation { duration: 120 } }
        Row {
            anchors.centerIn: parent
            spacing: 6
            Icon {
                name: "ic_fluent_add_20_regular"
                size: 18
                color: root.fg
            }
            Text {
                text: "新建页面"
                color: root.fg
                font.family: Qt.application.font.family
                font.pixelSize: 13
            }
        }
        MouseArea {
            id: nbMa
            anchors.fill: parent
            hoverEnabled: true
            enabled: whiteboardBackend.canAddPage
            onClicked: root.createPage()
        }
    }

    // 新建页：addPage 后 ListView 会先回弹到顶，期间设置 contentY 会被覆盖 →
    // 先置顶，采样等 contentY 稳定在 0 附近，再动画滚到底（回弹不算 moving，onMovingChanged 不可靠）。
    function createPage() {
        root.pendingScrollEnd = true
        root.settleStableCount = 0
        root.settleTicks = 0
        root.animRefired = false
        settleTimer.start()
        whiteboardBackend.addPage()
        list.contentY = 0
    }

    // 动画滚到底；内容不满一屏归 0，结束后 contentHeight 再变则补滚一次
    function animateToEnd() {
        if (!list) return
        var to = list.contentHeight - list.height
        if (to < 1) to = 0
        scrollToEndAnim.stop()
        scrollToEndAnim.to = to
        scrollToEndAnim.start()
    }

    // 回弹结束（contentY 稳定在 0 附近）后滚到底；2s 未稳定强制滚（兜底）
    property bool pendingScrollEnd: false
    property int settleStableCount: 0
    property int settleTicks: 0
    property bool animRefired: false
    Timer {
        id: settleTimer
        interval: 50
        repeat: true
        onTriggered: {
            if (!root.pendingScrollEnd) { stop(); return }
            root.settleTicks++
            var cy = list ? list.contentY : 0
            if (Math.abs(cy) < 0.05) {
                root.settleStableCount++
                if (root.settleStableCount >= 2) {
                    root.pendingScrollEnd = false
                    stop()
                    root.animateToEnd()
                    return
                }
            } else {
                root.settleStableCount = 0
            }
            if (root.settleTicks >= 40) {   // 2s 兜底
                root.pendingScrollEnd = false
                stop()
                root.animateToEnd()
            }
        }
    }

    NumberAnimation {
        id: scrollToEndAnim
        target: list
        property: "contentY"
        duration: 350
        easing.type: Easing.OutCubic
        onFinished: {
            // 懒加载致高度变化 → 补滚一次（最多一次）
            if (!list || root.animRefired) return
            var to = list.contentHeight - list.height
            if (to > 0 && Math.abs(list.contentY - to) > 1) {
                root.animRefired = true
                scrollToEndAnim.to = to
                scrollToEndAnim.start()
            }
        }
    }
    Connections {
        target: list
        function onContentHeightChanged() {
            // 新页致高度变化：重置采样避免用旧高度判稳；动画中则由 onFinished 补滚
            if (root.pendingScrollEnd) {
                root.settleStableCount = 0
                settleTimer.restart()
            }
        }
    }
}
