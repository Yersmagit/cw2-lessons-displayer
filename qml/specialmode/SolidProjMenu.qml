import QtQuick 2.15
import Qt5Compat.GraphicalEffects

// 测画方式菜单（正等测/斜二测）：选中圆柱/圆锥后由工具栏弹出。
// 选定后不自动关，直到开始画底面；小图与 Python 侧投影系数一致。
Item {
    id: root

    signal projSelected(string mode)

    // 小图画的立体图形（圆柱/圆锥），弹出前由工具栏设置
    property string figureKind: "cylinder"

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
    readonly property int cellGap: 6
    readonly property int cellH: 54
    readonly property int cellW: 63
    readonly property int items: 2
    readonly property int contentH: root.cellH
    readonly property var projItems: whiteboardBackend.solidProjItems
    // 当前测画方式（whiteboardBackend.solidProjMode）高亮
    readonly property string current: whiteboardBackend.solidProjMode

    width: root.cellW * root.items + root.cellGap * (root.items - 1) + 28
    // 14(上) + 内容 + 14(下)
    height: root.contentH + 28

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

    component ProjCell: Item {
        id: cell
        property string modeId: ""
        property string modeName: ""
        width: root.cellW
        height: root.cellH
        Rectangle {
            anchors.fill: parent
            radius: 10
            color: cellMa.containsMouse ? root.hoverColor
                 : (root.current === cell.modeId ? root.selectedColor : "transparent")
            Behavior on color { ColorAnimation { duration: 120 } }
        }
        ShapeIconPreview {
            objectName: "projPreview_" + cell.modeId
            anchors.horizontalCenter: parent.horizontalCenter
            y: 6
            width: parent.width - 16
            height: 22
            kind: root.figureKind
            projMode: cell.modeId
            // 固定 2px 与形状菜单小图一致，不跟笔触粗细变
            lineWidth: 2
            lineColor: lessonsBackend.penColor === "mono"
                         ? root.fg : root.colorFor(lessonsBackend.penColor)
        }
        Text {
            anchors.horizontalCenter: parent.horizontalCenter
            anchors.bottom: parent.bottom
            anchors.bottomMargin: 6
            text: cell.modeName
            color: root.current === cell.modeId ? root.fg : root.dimFg
            font.family: Qt.application.font.family
            font.pixelSize: 12
            font.bold: root.current === cell.modeId
        }
        MouseArea {
            id: cellMa
            anchors.fill: parent
            hoverEnabled: true
            onClicked: root.projSelected(cell.modeId)
        }
    }

    function colorFor(logical) {
        if (logical === "mono") return root.lightMode ? "#000000" : "#FFFFFF"
        var lightHex = {"red":"#C62828","blue":"#1565C0","green":"#2E7D32",
                        "orange":"#EF6C00","yellow":"#F9A825","cyan":"#00838F","purple":"#6A1B9A"}
        var darkHex = {"red":"#EF5350","blue":"#42A5F5","green":"#66BB6A",
                       "orange":"#FFA726","yellow":"#FFEE58","cyan":"#4DD0E1","purple":"#AB47BC"}
        return root.lightMode ? (lightHex[logical] || "#000000") : (darkHex[logical] || "#FFFFFF")
    }

    Row {
        id: projRow
        objectName: "projRow"
        anchors.horizontalCenter: parent.horizontalCenter
        y: 14
        spacing: root.cellGap
        Repeater {
            model: root.projItems
            delegate: ProjCell {
                required property var modelData
                modeId: modelData.id
                modeName: modelData.name
            }
        }
    }
}
