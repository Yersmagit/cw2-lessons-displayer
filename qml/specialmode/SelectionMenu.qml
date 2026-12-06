import QtQuick 2.15
import Qt5Compat.GraphicalEffects

// 浮动工具栏的二级菜单（自绘 Item，不依赖 Popup/Overlay）：kind = width | color | linestyle。
// 背景/边框/阴影同工具栏胶囊；显示与定位由 SelectionToolbar 控制。
Item {
    id: root
    signal widthSelected(real w)
    signal colorSelected(string c)
    signal lineStyleSelected(string style)

    property string kind: "width"
    property string title: "粗细"
    property real selectedWidth: 3.0     // 共同粗细；不同=0 → 不选中
    property string selectedColor: ""    // 共同逻辑色；不同=空 → 不选中
    readonly property int lineCellH: 50
    readonly property int lineCellGap: 6
    readonly property int lineRowSpacing: 2
    readonly property int lineColCount: 2
    readonly property int lineContentW: 232 - 16 * 2
    readonly property int lineCellW: Math.floor((root.lineContentW - root.lineCellGap
                                                 * (root.lineColCount - 1))
                                                / root.lineColCount) - 2

    readonly property bool lightMode: lessonsBackend.mode === "whiteboard"
    readonly property color fg: lightMode ? "#E6000000" : "#E6FFFFFF"
    readonly property color selBorder: lightMode ? "#FF000000" : "#FFFFFFFF"
    readonly property color capsuleColor: lightMode ? "#BBFFFFFF" : "#BB0A0A0A"
    readonly property color capsuleBorder: "#33FFFFFF"
    readonly property color hoverColor: lightMode ? "#0A000000" : "#20FFFFFF"
    readonly property color selectedColor2: lightMode ? "#14000000" : "#28FFFFFF"
    readonly property int capsuleRadius: 16
    readonly property real cellSize: 34
    readonly property real hitPadX: 7
    readonly property real hitPadY: 4
    readonly property var colorRow1: ["mono", "red", "blue", "green"]
    readonly property var colorRow2: ["orange", "yellow", "cyan", "purple"]

    // 逻辑色名 → 当前模式的 hex（浅色模式用深色，反之用浅色）。
    function colorFor(logical) {
        if (logical === "mono") return root.lightMode ? "#000000" : "#FFFFFF"
        var lh = {"red": "#C62828", "blue": "#1565C0", "green": "#2E7D32",
                  "orange": "#EF6C00", "yellow": "#F9A825", "cyan": "#00838F", "purple": "#6A1B9A"}
        var dh = {"red": "#EF5350", "blue": "#42A5F5", "green": "#66BB6A",
                  "orange": "#FFA726", "yellow": "#FFEE58", "cyan": "#4DD0E1", "purple": "#AB47BC"}
        return root.lightMode ? (lh[logical] || "#000000") : (dh[logical] || "#FFFFFF")
    }

    width: 232
    // 高度：粗细页 88、颜色页 132；线型页按行数算。
    readonly property int lineCount: Math.max(1, lessonsBackend.lineStyleItems.length)
    readonly property int lineRows: Math.ceil(root.lineCount / root.lineColCount)
    height: root.kind === "width" ? 88
          : root.kind === "color" ? 132
          : 16 * 2 + 16 + 8 + root.lineRows * root.lineCellH
            + (root.lineRows - 1) * root.lineRowSpacing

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

    component OptionCell: Item {
        property real innerRadius: 6
        property color fillColor: "transparent"
        property bool selected: false
        width: root.cellSize
        height: root.cellSize
        Rectangle {
            anchors.centerIn: parent
            width: innerRadius * 2
            height: innerRadius * 2
            radius: innerRadius
            color: fillColor
        }
        Rectangle {
            anchors.centerIn: parent
            width: (innerRadius + 5) * 2
            height: (innerRadius + 5) * 2
            radius: innerRadius + 5
            color: "transparent"
            border.width: selected ? 2 : 0
            border.color: selected ? root.selBorder : "transparent"
        }
    }

    Column {
        anchors.fill: parent
        anchors.margins: 16
        spacing: 8

        Text {
            text: root.title
            color: root.fg
            font.pixelSize: 12
            font.bold: true
        }

        // 填充用选中笔划的共同色，无共同色时按 mono。
        Row {
            visible: root.kind === "width"
            width: parent.width
            readonly property int n: 4
            spacing: (width - n * root.cellSize) / (n - 1)
            Repeater {
                model: [2, 3, 4.5, 6]
                delegate: OptionCell {
                    innerRadius: modelData + 2
                    fillColor: root.colorFor(root.selectedColor || "mono")
                    selected: root.selectedWidth === modelData
                    MouseArea {
                        anchors.centerIn: parent
                        width: parent.width + root.hitPadX * 2
                        height: parent.height + root.hitPadY * 2
                        onClicked: root.widthSelected(modelData)
                    }
                }
            }
        }

        Row {
            visible: root.kind === "color"
            width: parent.width
            readonly property int n: 4
            spacing: (width - n * root.cellSize) / (n - 1)
            Repeater {
                model: root.colorRow1
                delegate: OptionCell {
                    innerRadius: 8
                    fillColor: root.colorFor(modelData)
                    selected: root.selectedColor === modelData
                    MouseArea {
                        anchors.centerIn: parent
                        width: parent.width + root.hitPadX * 2
                        height: parent.height + root.hitPadY * 2
                        onClicked: root.colorSelected(modelData)
                    }
                }
            }
        }
        Row {
            visible: root.kind === "color"
            width: parent.width
            readonly property int n: 4
            spacing: (width - n * root.cellSize) / (n - 1)
            Repeater {
                model: root.colorRow2
                delegate: OptionCell {
                    innerRadius: 8
                    fillColor: root.colorFor(modelData)
                    selected: root.selectedColor === modelData
                    MouseArea {
                        anchors.centerIn: parent
                        width: parent.width + root.hitPadX * 2
                        height: parent.height + root.hitPadY * 2
                        onClicked: root.colorSelected(modelData)
                    }
                }
            }
        }

        // Grid 不能直接作 Column 子项再 anchors 居中，需外包普通 Item。
        Item {
            visible: root.kind === "linestyle"
            width: parent.width
            height: root.lineRows * root.lineCellH + (root.lineRows - 1) * root.lineRowSpacing
            Grid {
                columns: root.lineColCount
                columnSpacing: root.lineCellGap
                rowSpacing: root.lineRowSpacing
                anchors.horizontalCenter: parent.horizontalCenter
                Repeater {
                    model: lessonsBackend.lineStyleItems
                    delegate: Item {
                        required property var modelData
                        width: root.lineCellW
                        height: root.lineCellH
                        Rectangle {
                            anchors.fill: parent
                            radius: 8
                            color: lineMa.containsMouse ? root.hoverColor
                                 : (whiteboardBackend.selectionLineStyle === modelData.id
                                    ? root.selectedColor2 : "transparent")
                            Behavior on color { ColorAnimation { duration: 120 } }
                        }
                        LineStylePreview {
                            anchors.horizontalCenter: parent.horizontalCenter
                            y: 6
                            width: parent.width - 12
                            height: 20
                            styleId: modelData.id
                            lineWidth: 3
                            lineColor: root.fg
                        }
                        Text {
                            anchors.horizontalCenter: parent.horizontalCenter
                            anchors.bottom: parent.bottom
                            anchors.bottomMargin: 5
                            text: modelData.name
                            color: root.fg
                            font.family: Qt.application.font.family
                            font.pixelSize: 12
                            font.bold: whiteboardBackend.selectionLineStyle === modelData.id
                        }
                        MouseArea {
                            id: lineMa
                            anchors.fill: parent
                            hoverEnabled: true
                            onClicked: root.lineStyleSelected(modelData.id)
                        }
                    }
                }
            }
        }
    }
}
