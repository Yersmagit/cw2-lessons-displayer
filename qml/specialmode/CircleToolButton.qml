import QtQuick 2.15
import RinUI

// 工具栏圆形按钮：图标 + 文字竖排；hoverFade 时悬停改为降低内容不透明度（无圆背景）。
// 仅响应左键（右键由窗口级 rightClickArea 处理）；颜色/尺寸由使用处传入。
Item {
    id: root
    property string label: ""
    property string iconName: ""
    property color fg: "#E6000000"
    property color bgHover: "#26000000"
    property color bgPressed: "#40000000"
    property bool hoverFade: false
    property real hoverOpacity: 0.5
    property int btnSize: 56
    property int iconSize: 24
    property int fontSize: 12
    property bool acceptRightClick: false   // true：右键也接收并发出 rightClicked（用于弹出工具菜单）
    property bool showExpandIndicator: false
    property bool expandIndicatorRotated: false // 指示器旋转 180°（二级菜单已展开，提示可收回）
    property int expandIndicatorSize: 14
    property real expandGap: 0.5
    signal clicked()
    signal rightClicked()

    width: btnSize
    height: btnSize

    Rectangle {
        anchors.fill: parent
        radius: width / 2
        visible: !root.hoverFade
        color: ma.pressed ? root.bgPressed : (ma.containsMouse ? root.bgHover : "transparent")
        Behavior on color { ColorAnimation { duration: 120 } }
    }

    Column {
        anchors.horizontalCenter: parent.horizontalCenter
        anchors.verticalCenter: parent.verticalCenter
        anchors.verticalCenterOffset: 1
        spacing: 2
        opacity: root.hoverFade && ma.containsMouse ? root.hoverOpacity : 1.0
        Behavior on opacity { NumberAnimation { duration: 120 } }
        // 展开指示器：容器宽度动画让主图标水平让位；透明度渐变显隐，展开时旋转 180°。
        Item {
            id: iconRow
            anchors.horizontalCenter: parent.horizontalCenter
            anchors.horizontalCenterOffset: root.showExpandIndicator ? 2 : 0
            width: root.iconSize + (root.showExpandIndicator ? (root.expandGap + root.expandIndicatorSize) : 0)
            height: root.iconSize
            Behavior on width { NumberAnimation { duration: 150; easing.type: Easing.OutCubic } }
            Icon {
                name: root.iconName
                size: root.iconSize
                color: root.fg
                Behavior on color { ColorAnimation { duration: 150 } }
                x: 0
                anchors.verticalCenter: parent.verticalCenter
            }
            Icon {
                name: "ic_fluent_chevron_up_20_regular"
                size: root.expandIndicatorSize
                x: root.iconSize + root.expandGap
                anchors.verticalCenter: parent.verticalCenter
                opacity: root.showExpandIndicator ? 1 : 0
                visible: opacity > 0.01
                rotation: root.expandIndicatorRotated ? 180 : 0
                color: root.fg
                Behavior on opacity { NumberAnimation { duration: 150; easing.type: Easing.OutCubic } }
                Behavior on rotation { NumberAnimation { duration: 120; easing.type: Easing.OutCubic } }
            }
        }
        Text {
            text: root.label
            color: root.fg
            Behavior on color { ColorAnimation { duration: 150 } }
            font.family: Qt.application.font.family
            font.pixelSize: root.fontSize
            anchors.horizontalCenter: parent.horizontalCenter
        }
    }

    MouseArea {
        id: ma
        anchors.fill: parent
        hoverEnabled: true
        acceptedButtons: root.acceptRightClick ? (Qt.LeftButton | Qt.RightButton) : Qt.LeftButton
        // QML MouseArea 无 onRightClicked 信号，右键也在 onClicked 里用 mouse.button 区分
        onClicked: (mouse) => {
            if (mouse.button === Qt.RightButton) root.rightClicked()
            else root.clicked()
        }
    }
}
