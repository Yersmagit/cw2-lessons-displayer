import QtQuick 2.15
import Qt5Compat.GraphicalEffects

// 形状菜单：平面图形 / 立体图形 / 坐标系；选中即切形状工具，画完自动回退。
// 平面图形页最后一排只两列（多边形随心画）；各分类行数取最大值，切分类时高度稳定。
Item {
    id: root

    signal lineSelected(string style)

    // 深浅色（与工具栏一致：白板=浅色）
    readonly property bool lightMode: lessonsBackend.mode === "whiteboard"
    readonly property color fg: lightMode ? "#E6000000" : "#E6FFFFFF"
    readonly property color dimFg: lightMode ? "#61000000" : "#61FFFFFF"
    readonly property color capsuleColor: lightMode ? "#BBFFFFFF" : "#BB0A0A0A"
    readonly property color capsuleBorder: "#33FFFFFF"
    readonly property color hoverColor: lightMode ? "#0A000000" : "#20FFFFFF"
    readonly property color selectedColor: lightMode ? "#14000000" : "#28FFFFFF"
    readonly property int capsuleRadius: 16

    readonly property int rowSpacing: 2
    readonly property int shapeColCount: 3     // 平面图形页三列（最后一排两列见 shapeTail*）
    readonly property int cellGap: 6
    readonly property int cellH: 54
    // 顶部选项卡共用的底部指示条：宽 = 选项卡宽 * 0.6 - 10、居中贴底，切换时平移
    readonly property int chipH: 32
    readonly property int chipBarH: 3
    readonly property int chipBarRadius: 2      // ≥ 高/2 → Qt 自动夹成胶囊形
    readonly property int springLeadMs: 250
    readonly property int springTrailMs: 250
    readonly property int slideMs: 300
    readonly property int headGap: 16
    // 内容宽平分后各减 2px 留余量，网格整体居中
    readonly property int contentW: root.width - 28
    readonly property int cellW: Math.floor((root.contentW - root.cellGap * (root.colCount - 1))
                                            / root.colCount) - 2
    readonly property int shapeCellW: Math.floor((root.contentW - root.cellGap * (root.shapeColCount - 1))
                                                 / root.shapeColCount) - 2
    // 平面页最后一排只两列，宽度对齐三列网格总宽
    readonly property var shapeTailItems: root.shapeItems.length > 0
                                          ? root.shapeItems.slice(root.shapeItems.length - 1) : []
    readonly property var shapeMainItems: root.shapeItems.slice(0, Math.max(0, root.shapeItems.length - 1))
    readonly property int shapeTailCols: 2
    readonly property int shapeTailW: root.shapeColCount * root.shapeCellW
                                      + (root.shapeColCount - 1) * root.cellGap
    readonly property int shapeTailCellW: Math.floor((root.shapeTailW - root.cellGap) / root.shapeTailCols) - 2
    // 行数按条目数动态算，三分类取最大值 → 切分类时高度稳定
    readonly property int shapeMainRows: Math.max(1, Math.ceil(root.shapeMainItems.length / root.shapeColCount))
    readonly property int shapeRows: root.shapeMainRows + (root.shapeTailItems.length > 0 ? 1 : 0)
    readonly property int solidRows: Math.max(1, Math.ceil(root.solidItems.length / root.shapeColCount))
    // 坐标系页每行两列（格子更宽）
    readonly property int axisColCount: 2
    readonly property int axisCellW: Math.floor((root.contentW - root.cellGap) / root.axisColCount) - 2
    readonly property int axisRows: Math.max(1, Math.ceil(root.axisItems.length / root.axisColCount))
    readonly property int rows: Math.max(root.shapeRows, root.solidRows, root.axisRows)
    // 0=平面图形 1=立体形状 2=坐标系
    property int category: 0
    readonly property int categoryCount: 3
    readonly property var shapeItems: lessonsBackend.shapeItems
    // 立体图形/坐标系的形状引擎在后端注册（main.py），这里只消费条目
    readonly property var solidItems: lessonsBackend.solidItems
    readonly property var axisItems: lessonsBackend.axisItems

    // 预览线宽跟随笔粗细，至少 3px（细线在菜单里看不清）
    readonly property real previewW: Math.max(3, lessonsBackend.penWidth)
    readonly property color previewColor: lessonsBackend.penColor === "mono"
                                           ? fg : root.colorFor(lessonsBackend.penColor)

    // 直接公式算高：Column.implicitHeight 要等布局抛光，而打开菜单时立刻要用 height 定位
    readonly property int contentH: root.rows * root.cellH + (root.rows - 1) * root.rowSpacing
    // 前几排总高 → 最后一排 y 直算（避免 positioner 首帧高 0 跳位）
    readonly property int shapeMainH: root.shapeMainRows * root.cellH
                                      + (root.shapeMainRows - 1) * root.rowSpacing
    width: 236
    height: root.contentH + 14 + root.chipH + root.headGap + 14

    function colorFor(logical) {
        if (logical === "mono") return root.lightMode ? "#000000" : "#FFFFFF"
        var lightHex = {"red":"#C62828","blue":"#1565C0","green":"#2E7D32",
                        "orange":"#EF6C00","yellow":"#F9A825","cyan":"#00838F","purple":"#6A1B9A"}
        var darkHex = {"red":"#EF5350","blue":"#42A5F5","green":"#66BB6A",
                       "orange":"#FFA726","yellow":"#FFEE58","cyan":"#4DD0E1","purple":"#AB47BC"}
        return root.lightMode ? (lightHex[logical] || "#000000") : (darkHex[logical] || "#FFFFFF")
    }

    // 预览用同一套顶点公式（与 Python 侧 _figure_points 一致）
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

    component CategoryChip: Item {
        id: chip
        objectName: "categoryChip_" + chip.label
        property string label: ""
        property int index: 0
        property bool active: false
        width: chipText.implicitWidth + 22
        height: root.chipH
        Rectangle {
            id: chipBg
            objectName: "categoryChipBg_" + chip.label
            anchors.fill: parent
            radius: height / 2
            color: chip.active ? root.selectedColor
                 : (chipMa.containsMouse ? root.hoverColor : "transparent")
            Behavior on color { ColorAnimation { duration: 120 } }
            Text {
                id: chipText
                anchors.centerIn: parent
                text: chip.label
                color: root.fg
                font.family: Qt.application.font.family
                font.pixelSize: 12
                font.bold: chip.active
            }
            MouseArea {
                id: chipMa
                anchors.fill: parent
                hoverEnabled: true
                onClicked: chip.active ? undefined : (root.category = chip.index)
            }
        }
    }

    component ShapeCell: Item {
        id: scell
        property string shapeId: ""
        property string shapeName: ""
        // 所属分类页；非当前页不接收点击
        property int pageIndex: 0
        property int cellWidth: root.shapeCellW
        width: scell.cellWidth
        height: root.cellH
        Rectangle {
            anchors.fill: parent
            radius: 10
            color: scellMa.containsMouse ? root.hoverColor
                 : (lessonsBackend.lineStyle === scell.shapeId ? root.selectedColor : "transparent")
            Behavior on color { ColorAnimation { duration: 120 } }
        }
        ShapeIconPreview {
            anchors.horizontalCenter: parent.horizontalCenter
            y: 7
            width: 26
            height: 24
            kind: scell.shapeId
            // 小图固定正等测，不随测画方式变
            projMode: "iso"
            lineWidth: 2
            lineColor: root.previewColor
        }
        Text {
            anchors.horizontalCenter: parent.horizontalCenter
            anchors.bottom: parent.bottom
            anchors.bottomMargin: 6
            text: scell.shapeName
            color: lessonsBackend.lineStyle === scell.shapeId ? root.fg : root.dimFg
            font.family: Qt.application.font.family
            font.pixelSize: 12
            font.bold: lessonsBackend.lineStyle === scell.shapeId
        }
        MouseArea {
            id: scellMa
            anchors.fill: parent
            hoverEnabled: true
            enabled: root.category === scell.pageIndex
            onClicked: root.lineSelected(scell.shapeId)
        }
    }

    Column {
        id: col
        x: 14
        y: 14
        width: parent.width - 28
        spacing: root.headGap

        Item {
            id: chipArea
            objectName: "categoryChipArea"
            width: chipRow.width
            height: chipRow.height
            // 组件完成前不播动画（初始赋值会触发 Behavior）
            property bool animReady: false
            Component.onCompleted: animReady = true

            Row {
                id: chipRow
                spacing: 0
                CategoryChip { id: chipShape; label: "平面图形"; index: 0; active: root.category === 0 }
                CategoryChip { id: chipSolid; label: "立体图形"; index: 1; active: root.category === 1 }
                CategoryChip { id: chipAxis; label: "坐标系"; index: 2; active: root.category === 2 }
                readonly property var chips: [chipShape, chipSolid, chipAxis]
            }

            // 三个选项卡共用一条指示条：先行端 OutCubic、跟随端 InOutQuad，两端速度差做出弹簧。
            // 不能用 Behavior 绑定 easing/duration：参数只在首次动画求值，反向切换会沿用旧角色。
            Rectangle {
                id: chipIndicator
                objectName: "categoryIndicator"
                readonly property var target: chipRow.chips[Math.max(0, Math.min(root.categoryCount - 1,
                                                                                root.category))]
                readonly property real inset: target ? (target.width * 0.2 + 5) : 0
                readonly property real targetLeft: target ? (target.x + inset) : 0
                readonly property real targetRight: target ? (target.x + target.width - inset) : 0
                property real leftEdge: 0
                property real rightEdge: 0
                x: leftEdge
                y: root.chipH - root.chipBarH
                width: Math.max(0, rightEdge - leftEdge)
                height: root.chipBarH
                radius: root.chipBarRadius
                color: root.fg

                NumberAnimation {
                    id: aLeftLead
                    target: chipIndicator; property: "leftEdge"
                    duration: root.springLeadMs; easing.type: Easing.OutCubic
                }
                NumberAnimation {
                    id: aLeftTrail
                    target: chipIndicator; property: "leftEdge"
                    duration: root.springTrailMs; easing.type: Easing.InOutQuad
                }
                NumberAnimation {
                    id: aRightLead
                    target: chipIndicator; property: "rightEdge"
                    duration: root.springLeadMs; easing.type: Easing.OutCubic
                }
                NumberAnimation {
                    id: aRightTrail
                    target: chipIndicator; property: "rightEdge"
                    duration: root.springTrailMs; easing.type: Easing.InOutQuad
                }

                function stopSpring() {
                    aLeftLead.stop()
                    aLeftTrail.stop()
                    aRightLead.stop()
                    aRightTrail.stop()
                }
                // 不播动画直接落到目标（初始化/菜单重开）
                function snapToTarget() {
                    stopSpring()
                    leftEdge = targetLeft
                    rightEdge = targetRight
                }
                function applySpring(fromCat, toCat) {
                    stopSpring()
                    var t = chipRow.chips[Math.max(0, Math.min(root.categoryCount - 1, toCat))]
                    if (!t) return
                    var ins = t.width * 0.2 + 5
                    var tl = t.x + ins
                    var tr = t.x + t.width - ins
                    var l0 = leftEdge
                    var r0 = rightEdge
                    if (toCat > fromCat) {
                        aRightLead.from = r0; aRightLead.to = tr; aRightLead.start()
                        aLeftTrail.from = l0; aLeftTrail.to = tl; aLeftTrail.start()
                    } else if (toCat < fromCat) {
                        aLeftLead.from = l0; aLeftLead.to = tl; aLeftLead.start()
                        aRightTrail.from = r0; aRightTrail.to = tr; aRightTrail.start()
                    } else {
                        snapToTarget()
                    }
                }
                Component.onCompleted: snapToTarget()
                property int lastCat: 0
                onTargetChanged: {
                    if (chipArea.animReady)
                        applySpring(lastCat, root.category)
                    else
                        snapToTarget()
                    lastCat = root.category
                }
            }
        }

        // 各页整页横向平移 + 渐隐渐显（OutQuad），滑出页裁在内容区内
        Item {
            id: contentArea
            objectName: "categoryContentArea"
            width: parent.width
            height: root.contentH
            clip: true        // 裁掉滑出页
            readonly property real slideW: width
            property bool animReady: false         // 创建阶段不播动画
            Component.onCompleted: animReady = true

            // 平面页：三列网格 + 最后一排两列，整页一起滑动
            Item {
                id: shapePage
                objectName: "shapePage"
                width: parent.width
                height: root.contentH
                x: (parent.width - width) / 2 + (0 - root.category) * parent.slideW
                opacity: root.category === 0 ? 1 : 0
                visible: opacity > 0.01
                Behavior on x {
                    enabled: contentArea.animReady
                    NumberAnimation { duration: root.slideMs; easing.type: Easing.OutQuad }
                }
                Behavior on opacity {
                    enabled: contentArea.animReady
                    NumberAnimation { duration: root.slideMs; easing.type: Easing.OutQuad }
                }

                Grid {
                    id: shapeGrid
                    objectName: "shapeGrid"
                    columns: root.shapeColCount
                    columnSpacing: root.cellGap
                    rowSpacing: root.rowSpacing
                    x: (parent.width - width) / 2
                    Repeater {
                        model: root.shapeMainItems
                        delegate: ShapeCell {
                            required property var modelData
                            shapeId: modelData.id
                            shapeName: modelData.name
                        }
                    }
                }

                Grid {
                    id: shapeTailGrid
                    objectName: "shapeTailGrid"
                    columns: root.shapeTailCols
                    columnSpacing: root.cellGap
                    rowSpacing: root.rowSpacing
                    x: shapeGrid.x
                    y: root.shapeMainH + root.rowSpacing
                    Repeater {
                        model: root.shapeTailItems
                        delegate: ShapeCell {
                            required property var modelData
                            shapeId: modelData.id
                            shapeName: modelData.name
                            cellWidth: root.shapeTailCellW
                        }
                    }
                }
            }

            // 立体页：三列，格子尺寸与平面页一致
            Item {
                id: solidPage
                objectName: "solidPage"
                width: parent.width
                height: root.contentH
                x: (parent.width - width) / 2 + (1 - root.category) * parent.slideW
                opacity: root.category === 1 ? 1 : 0
                visible: opacity > 0.01
                Behavior on x {
                    enabled: contentArea.animReady
                    NumberAnimation { duration: root.slideMs; easing.type: Easing.OutQuad }
                }
                Behavior on opacity {
                    enabled: contentArea.animReady
                    NumberAnimation { duration: root.slideMs; easing.type: Easing.OutQuad }
                }

                Grid {
                    id: solidGrid
                    objectName: "solidGrid"
                    columns: root.shapeColCount
                    columnSpacing: root.cellGap
                    rowSpacing: root.rowSpacing
                    x: (parent.width - width) / 2
                    Repeater {
                        model: root.solidItems
                        delegate: ShapeCell {
                            required property var modelData
                            shapeId: modelData.id
                            shapeName: modelData.name
                            pageIndex: 1
                        }
                    }
                }
            }

            // 坐标系页：两列，格子宽对齐三列网格总宽
            Item {
                id: axisPage
                objectName: "axisPage"
                width: parent.width
                height: root.contentH
                x: (parent.width - width) / 2 + (2 - root.category) * parent.slideW
                opacity: root.category === 2 ? 1 : 0
                visible: opacity > 0.01
                Behavior on x {
                    enabled: contentArea.animReady
                    NumberAnimation { duration: root.slideMs; easing.type: Easing.OutQuad }
                }
                Behavior on opacity {
                    enabled: contentArea.animReady
                    NumberAnimation { duration: root.slideMs; easing.type: Easing.OutQuad }
                }

                Grid {
                    id: axisGrid
                    objectName: "axisGrid"
                    columns: root.axisColCount
                    columnSpacing: root.cellGap
                    rowSpacing: root.rowSpacing
                    x: (parent.width - width) / 2
                    Repeater {
                        model: root.axisItems
                        delegate: ShapeCell {
                            required property var modelData
                            shapeId: modelData.id
                            shapeName: modelData.name
                            cellWidth: root.axisCellW
                            pageIndex: 2
                        }
                    }
                }
            }
        }
    }
}
