import QtQuick 2.15
import QtQuick 2.15 as QQ
import QtQuick.Shapes 1.15
import RinUI
import "."

// 文件管理页（自绘），尺寸/配色对齐设计稿「文件管理页样式 light/dark.svg」。
// 由 Overlay 经 Loader 按需加载、关闭即销毁；缩略图 cache:false，后端缓存由 closeDataManager 清空。
Item {
    id: root
    objectName: "dataManagerPanel"

    signal closeRequested()
    signal pageActivated(int index)
    signal historyActivated(string file)

    readonly property bool lightMode: lessonsBackend.mode === "whiteboard"
    readonly property color fg: lightMode ? "#000000" : "#FFFFFF"
    readonly property color dimFg: lightMode ? "#99000000" : "#99FFFFFF"
    readonly property color panelColor: lightMode ? "#F2F2F2" : "#292929"
    readonly property color cardColor: lightMode ? "#FAFFFFFF" : "#0AFFFFFF"
    readonly property color cardBorderColor: lightMode ? "#E6E6E6" : "#0A000000"
    readonly property int cardBorderWidth: 1        // 固定 1px
    readonly property color pickColor: lightMode ? "#1A000000" : "#26F2F2F2"
    readonly property color hoverColor: lightMode ? "#0D000000" : "#1AFFFFFF"

    // 尺寸（设计稿换算，全部取整数）
    readonly property int cardY: 61                // 61 = 标题栏高
    readonly property int cardRadius: 16
    readonly property int cardPadX: 32             // 4 列刚好排满 152 格
    readonly property int cardPadTop: 26
    readonly property int cardPadBottom: 0
    readonly property int blockGap: 10
    readonly property int sectionGap: 10           // 两段间共留 30
    readonly property int sectionTitleH: 20
    readonly property int tileGap: 9
    readonly property int tileRowGap: 10
    readonly property int columns: 4
    readonly property int sidebarX: 28
    readonly property int sidebarY: 70
    readonly property int sidebarW: 180
    readonly property int tabItemH: 36
    readonly property int tabItemGap: 5
    readonly property int tabRadius: 8
    readonly property int tabIconX: 12
    readonly property int tabIconSize: 20
    // history 图标上游字体偏移，单图标微调
    readonly property int tabIconSizeRecent: root.tabIconSize + 2
    readonly property int tabIconDyRecent: 0
    readonly property int tabIconDxRecent: -1
    readonly property int tabTextX: 41
    readonly property int tabPillW: 3
    readonly property int tabPillH: 16
    readonly property int tabPillRadius: 2         // ≥ 宽/2 时 Qt 自动夹成胶囊
    readonly property int tabSpringLeadMs: 250
    readonly property int tabSpringTrailMs: 220
    readonly property int tilePad: 12              // (152-128)/2
    readonly property int tileRadius: 8
    readonly property int thumbRadius: 4
    readonly property int thumbLoadStepMs: 25   // 名次 × 25ms = 启动延迟
    readonly property int thumbWDesign: 128
    readonly property int thumbHDesign: 80
    readonly property int tileWDesign: root.thumbWDesign + root.tilePad * 2     // = 152
    readonly property real thumbAspect: 128 / 80

    property int tab: 0
    readonly property var tabLabels: ["最近打开", "保存", "另存至", "导出图片"]
    readonly property var tabIcons: ["ic_fluent_history_20_regular",
                                     "ic_fluent_save_20_regular",
                                     "ic_fluent_save_edit_20_regular",
                                     "ic_fluent_image_arrow_forward_20_regular"]

    // 历史页面项 = {file, title, mtime}
    property var openPages: []
    property var historyPages: []
    // 并入缩略图 URL 破缓存：同一 URL 会命中 QML 图片缓存
    property int openTick: 0

    // 宽度按内容定；高度上限 660（视口随之减 60）
    width: Math.round(Math.max(360, Math.min((parent ? parent.width : 1000) * 0.86, root.fullPanelW)))
    height: Math.round(Math.max(280, Math.min((parent ? parent.height : 700) * 0.86, 660)))

    readonly property int sidebarEnd: root.sidebarX + root.sidebarW          // 208
    readonly property int sideGutter: 20      // 设计稿 228-208
    readonly property int fullCardW: root.columns * root.tileWDesign
                                     + (root.columns - 1) * root.tileGap
                                     + root.cardPadX * 2 + root.cardBorderWidth * 2
    // 卡片贴住面板右沿，右侧不留空
    readonly property int fullPanelW: root.sidebarEnd + root.sideGutter + root.fullCardW
    readonly property int roomW: root.width - root.sidebarEnd
    readonly property int cardH: root.height - root.cardY
    readonly property int cardX: root.sidebarEnd + root.sideGutter
    readonly property int cardW: Math.max(240,
                                    Math.min(root.fullCardW, root.roomW - root.sideGutter))
    readonly property int availW: root.cardW - root.cardPadX * 2 - root.cardBorderWidth * 2
    readonly property int tileW: Math.max(60, Math.min(root.tileWDesign,
                                    Math.floor((root.availW - (columns - 1) * root.tileGap) / columns)))
    readonly property int thumbW: Math.max(40, root.tileW - root.tilePad * 2)
    readonly property int thumbH: Math.round(root.thumbW / root.thumbAspect)
    readonly property int contentW: root.columns * root.tileW + (root.columns - 1) * root.tileGap
    readonly property int scrollX: root.cardX + root.cardPadX + root.cardBorderWidth
    readonly property int scrollY: root.cardY + root.cardPadTop
    // 滚动区右铺到卡片内右沿 → RinUI 滚动条贴最右，右侧内边距落在滚动区内
    readonly property int scrollW: root.cardW - root.cardPadX - root.cardBorderWidth * 2
    readonly property int scrollH: root.cardH - root.cardPadTop - root.cardPadBottom

    function syncOpenPages() {
        var out = []
        var n = whiteboardBackend.pageCount
        for (var i = 0; i < n; i++) out.push(i)
        root.openPages = out
    }
    function syncHistoryPages() {
        var hp = whiteboardBackend.historyPages
        root.historyPages = (hp !== undefined && hp !== null) ? hp : []
    }

    // 缩略图加载时序：已打开页在前、历史页在后，段内按 mtime 倒序排队；
    // 名次 × thumbLoadStepMs = 启动延迟，越新的缩略图越先加载。
    property var openLoadOrder: []
    property var histLoadOrder: []

    function rankOf(order, i) {
        var k = order.indexOf(i)
        return k < 0 ? 0 : k
    }
    function loadDelayFor(isHist, i) {
        var k = rankOf(isHist ? root.histLoadOrder : root.openLoadOrder, i)
                + (isHist ? root.openLoadOrder.length : 0)
        return k * root.thumbLoadStepMs
    }
    function rebuildLoadOrder() {
        var mt = whiteboardBackend.pageMtimes
        mt = (mt !== undefined && mt !== null) ? mt : []
        var n = whiteboardBackend.pageCount
        var o = []
        for (var i = 0; i < n; i++) o.push(i)
        o.sort(function (a, b) { return (Number(mt[b]) || 0) - (Number(mt[a]) || 0) })

        var hp = root.historyPages
        var h = []
        for (var j = 0; j < hp.length; j++) h.push(j)
        h.sort(function (a, b) {
            return (Number(hp[b].mtime) || 0) - (Number(hp[a].mtime) || 0)
        })

        root.openLoadOrder = o
        root.histLoadOrder = h
    }

    function refreshAll() {
        root.openTick++
        syncOpenPages()
        syncHistoryPages()
        rebuildLoadOrder()
    }
    Component.onCompleted: refreshAll()

    Connections {
        target: whiteboardBackend
        function onPageChanged() { root.syncOpenPages(); root.rebuildLoadOrder() }
        function onThumbsChanged() { root.openTick++ }
        function onHistoryChanged() { root.syncHistoryPages(); root.rebuildLoadOrder() }
    }

    Rectangle {
        id: panelBg
        anchors.fill: parent
        radius: root.cardRadius
        color: root.panelColor
    }
    // 吞掉点击避免落到蒙层关闭；必须声明在内容之前
    MouseArea {
        anchors.fill: parent
        acceptedButtons: Qt.LeftButton
    }

    QQ.Text {
        objectName: "dataManagerTitle"
        x: 29
        y: 24
        text: "文件管理"
        color: root.fg
        font.family: Qt.application.font.family
        font.pixelSize: 20
        font.bold: true
    }
    Item {
        id: closeBtn
        objectName: "dataManagerCloseBtn"
        width: 40
        height: 40
        x: root.width - 15 - width
        y: 12
        Rectangle {
            anchors.fill: parent
            radius: width / 2
            color: closeMa.containsMouse ? root.hoverColor : "transparent"
            Behavior on color { ColorAnimation { duration: 120 } }
        }
        Icon {
            anchors.centerIn: parent
            name: "ic_fluent_dismiss_20_regular"
            size: 20
            color: root.fg
        }
        MouseArea {
            id: closeMa
            anchors.fill: parent
            hoverEnabled: true
            cursorShape: Qt.PointingHandCursor
            onClicked: root.closeRequested()
        }
    }

    component DmTab: Item {
        id: tabItem
        objectName: "dataManagerTab_" + tabItem.label
        property string label: ""
        property string icon: ""
        property int index: 0
        property bool active: false
        property int iconSize: root.tabIconSize
        property int iconDy: 0
        property int iconDx: 0
        width: root.sidebarW
        height: root.tabItemH

        Rectangle {
            anchors.fill: parent
            radius: root.tabRadius
            color: tabItem.active ? root.pickColor
                                  : (tabMa.containsMouse ? root.hoverColor : "transparent")
            Behavior on color { ColorAnimation { duration: 120 } }
        }
        Icon {
            id: tabIcon
            x: root.tabIconX + tabItem.iconDx
            anchors.verticalCenter: parent.verticalCenter
            anchors.verticalCenterOffset: tabItem.iconDy
            name: tabItem.icon
            size: tabItem.iconSize
            color: root.fg
        }
        QQ.Text {
            anchors.left: parent.left
            anchors.leftMargin: root.tabTextX
            anchors.right: parent.right
            anchors.rightMargin: 12
            anchors.verticalCenter: parent.verticalCenter
            anchors.verticalCenterOffset: 1
            text: tabItem.label
            color: root.fg
            font.family: Qt.application.font.family
            font.pixelSize: 13
            elide: QQ.Text.ElideRight
        }
        MouseArea {
            id: tabMa
            anchors.fill: parent
            hoverEnabled: true
            cursorShape: Qt.PointingHandCursor
            onClicked: root.tab = tabItem.index
        }
    }

    Item {
        id: sidebar
        objectName: "dataManagerTabBar"
        x: root.sidebarX
        y: root.sidebarY
        width: root.sidebarW
        height: root.tabItemH * 4 + root.tabItemGap * 3
        // 字体度量未稳定前不播指示条动画
        property bool animReady: false
        Component.onCompleted: animReady = true

        Column {
            id: tabColumn
            objectName: "dataManagerTabRow"
            width: parent.width
            spacing: root.tabItemGap
            DmTab { id: tabRecent; label: "最近打开"; icon: root.tabIcons[0]; index: 0
                    iconSize: root.tabIconSizeRecent
                    iconDy: root.tabIconDyRecent; iconDx: root.tabIconDxRecent
                    active: root.tab === 0 }
            DmTab { id: tabSave; label: "保存"; icon: root.tabIcons[1]; index: 1; active: root.tab === 1 }
            DmTab { id: tabSaveAs; label: "另存至"; icon: root.tabIcons[2]; index: 2; active: root.tab === 2 }
            DmTab { id: tabExportBtn; label: "导出图片"; icon: root.tabIcons[3]; index: 3; active: root.tab === 3 }
            readonly property var tabs: [tabRecent, tabSave, tabSaveAs, tabExportBtn]
        }

        // 弹簧指示条与图形菜单同款：向下切下端先行、向上切上端先行。
        // 不能用 Behavior + 按方向绑定 easing（绑定只求值一次，反向会沿用旧角色）→ 4 个显式 NumberAnimation。
        Rectangle {
            id: tabIndicator
            objectName: "dataManagerTabIndicator"
            readonly property var target: tabColumn.tabs[Math.max(0, Math.min(root.tabLabels.length - 1,
                                                                              root.tab))]
            readonly property real targetTop: target
                ? (target.mapToItem(sidebar, 0, 0).y + (target.height - root.tabPillH) / 2) : 0
            readonly property real targetBottom: targetTop + root.tabPillH
            property real topEdge: 0
            property real bottomEdge: 0
            x: 0
            y: topEdge
            width: root.tabPillW
            height: Math.max(0, bottomEdge - topEdge)
            radius: root.tabPillRadius
            color: root.fg

            NumberAnimation {
                id: aTopLead
                target: tabIndicator; property: "topEdge"
                duration: root.tabSpringLeadMs; easing.type: Easing.OutCubic
            }
            NumberAnimation {
                id: aTopTrail
                target: tabIndicator; property: "topEdge"
                duration: root.tabSpringTrailMs; easing.type: Easing.InOutQuad
            }
            NumberAnimation {
                id: aBottomLead
                target: tabIndicator; property: "bottomEdge"
                duration: root.tabSpringLeadMs; easing.type: Easing.OutCubic
            }
            NumberAnimation {
                id: aBottomTrail
                target: tabIndicator; property: "bottomEdge"
                duration: root.tabSpringTrailMs; easing.type: Easing.InOutQuad
            }

            function stopSpring() {
                aTopLead.stop()
                aTopTrail.stop()
                aBottomLead.stop()
                aBottomTrail.stop()
            }
            // 初始化/未就绪时直接落位，不播动画
            function snapToTarget() {
                stopSpring()
                topEdge = targetTop
                bottomEdge = targetBottom
            }
            function applySpring(fromTab, toTab) {
                stopSpring()
                var t = tabColumn.tabs[Math.max(0, Math.min(root.tabLabels.length - 1, toTab))]
                if (!t)
                    return
                var tl = t.mapToItem(sidebar, 0, 0).y + (t.height - root.tabPillH) / 2
                var tb = tl + root.tabPillH
                var t0 = topEdge
                var b0 = bottomEdge
                if (toTab > fromTab) {
                    aBottomLead.from = b0; aBottomLead.to = tb; aBottomLead.start()
                    aTopTrail.from = t0; aTopTrail.to = tl; aTopTrail.start()
                } else if (toTab < fromTab) {
                    aTopLead.from = t0; aTopLead.to = tl; aTopLead.start()
                    aBottomTrail.from = b0; aBottomTrail.to = tb; aBottomTrail.start()
                } else {
                    snapToTarget()
                }
            }

            Component.onCompleted: snapToTarget()
            property int lastTab: 0
            onTargetChanged: {
                if (sidebar.animReady)
                    applySpring(lastTab, root.tab)
                else
                    snapToTarget()
                lastTab = root.tab
            }
        }
    }

    // Rectangle 不支持逐角圆角 → 用 Shape；卡片只有左上/右下圆角。
    // 描边只画上边+左边+左上圆角：右侧/下侧与面板边缘重合。
    Shape {
        id: card
        objectName: "dataManagerCard"
        x: root.cardX
        y: root.cardY
        width: root.cardW
        height: root.cardH
        antialiasing: true

        readonly property int rad: root.cardRadius

        ShapePath {
            fillColor: root.cardColor
            strokeColor: "transparent"
            strokeWidth: 0

            startX: card.rad
            startY: 0
            PathLine { x: card.width; y: 0 }
            PathLine { x: card.width; y: card.height - card.rad }
            PathArc {
                x: card.width - card.rad
                y: card.height
                radiusX: card.rad
                radiusY: card.rad
                direction: PathArc.Clockwise
            }
            PathLine { x: 0; y: card.height }
            PathLine { x: 0; y: card.rad }
            PathArc {
                x: card.rad
                y: 0
                radiusX: card.rad
                radiusY: card.rad
                direction: PathArc.Clockwise
            }
        }

        // 开放路径内缩 0.5px，让 1px 描边完整落在卡片内
        ShapePath {
            fillColor: "transparent"
            strokeColor: root.cardBorderColor
            strokeWidth: root.cardBorderWidth
            capStyle: ShapePath.FlatCap
            joinStyle: ShapePath.MiterJoin

            startX: card.width
            startY: 0.5
            PathLine { x: card.rad; y: 0.5 }
            PathArc {
                x: 0.5
                y: card.rad
                radiusX: card.rad - 0.5
                radiusY: card.rad - 0.5
                direction: PathArc.Counterclockwise
            }
            PathLine { x: 0.5; y: card.height }
        }
    }

    component SectionTitle: QQ.Text {
        width: parent ? parent.width : 0
        height: root.sectionTitleH
        color: root.fg
        font.family: Qt.application.font.family
        font.pixelSize: 15
        font.bold: true
        verticalAlignment: QQ.Text.AlignVCenter
    }

    Flickable {
        id: flick
        objectName: "dataManagerScroll"
        visible: root.tab === 0
        x: root.scrollX
        y: root.scrollY
        width: root.scrollW
        height: root.scrollH
        contentWidth: width
        contentHeight: contentCol.height
        clip: true
        boundsBehavior: Flickable.StopAtBounds
        flickableDirection: Flickable.VerticalFlick
        ScrollBar.vertical: ScrollBar {
            policy: ScrollBar.AsNeeded
        }

        Column {
            id: contentCol
            width: root.contentW
            spacing: root.blockGap

            SectionTitle {
                objectName: "dataManagerOpenTitle"
                text: "已打开的页面"
            }
            Grid {
                id: openGrid
                objectName: "dataManagerOpenGrid"
                columns: root.columns
                columnSpacing: root.tileGap
                rowSpacing: root.tileRowGap
                Repeater {
                    model: root.openPages
                    delegate: PageTile {
                        required property var modelData
                        required property int index
                        width: root.tileW
                        thumbW: root.thumbW
                        thumbH: root.thumbH
                        pad: root.tilePad
                        loadDelay: root.loadDelayFor(false, index)
                        title: String(modelData + 1)
                        current: modelData === whiteboardBackend.currentPage
                        source: "image://whiteboard/thumb?page=" + modelData
                                + "&v=" + whiteboardBackend.thumbVersion
                                + "&o=" + root.openTick
                        onActivated: root.pageActivated(modelData)
                    }
                }
            }

            Item { width: 1; height: root.sectionGap }   // 设计稿 39

            SectionTitle {
                objectName: "dataManagerHistoryTitle"
                text: "历史页面"
            }
            QQ.Text {
                objectName: "dataManagerHistoryEmpty"
                visible: root.historyPages.length === 0
                width: parent.width
                height: root.sectionTitleH
                text: "暂无历史页面"
                color: root.dimFg
                font.family: Qt.application.font.family
                font.pixelSize: 13
                horizontalAlignment: QQ.Text.AlignHCenter
                verticalAlignment: QQ.Text.AlignVCenter
            }
            Grid {
                id: histGrid
                objectName: "dataManagerHistoryGrid"
                columns: root.columns
                columnSpacing: root.tileGap
                rowSpacing: root.tileRowGap
                Repeater {
                    model: root.historyPages
                    delegate: PageTile {
                        required property var modelData
                        required property int index
                        width: root.tileW
                        thumbW: root.thumbW
                        thumbH: root.thumbH
                        pad: root.tilePad
                        loadDelay: root.loadDelayFor(true, index)
                        title: String(modelData.title || "")
                        source: "image://whiteboard/hist?file=" + modelData.file
                                + "&v=" + Math.round(Number(modelData.mtime) || 0)
                                + "&o=" + root.openTick
                        onActivated: root.historyActivated(String(modelData.file || ""))
                    }
                }
            }
            Item { width: 1; height: root.blockGap }
        }
    }

    // 其余选项卡暂未实装：空页占位
    QQ.Text {
        objectName: "dataManagerPlaceholder"
        visible: root.tab !== 0
        x: root.scrollX
        y: root.scrollY
        width: root.scrollW
        height: root.scrollH
        text: "暂未实装"
        color: root.dimFg
        font.family: Qt.application.font.family
        font.pixelSize: 13
        horizontalAlignment: QQ.Text.AlignHCenter
        verticalAlignment: QQ.Text.AlignVCenter
    }
}
