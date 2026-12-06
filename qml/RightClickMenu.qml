import QtQuick 2.15
import QtQuick.Window 2.15
import QtQuick.Controls 2.15
import QtQuick.Layouts 1.15
import RinUI

// 右键菜单（复用 RinUI Menu）：一般模式仅“设置”，特殊模式加“退出xx模式”。
Menu {
    id: root

    signal settingsRequested()

    position: Position.None  // 手动定位，不跳到父项下方

    // 手动定位时 RinUI 默认动画无位移，自行实现
    enter: Transition {
        ParallelAnimation {
            NumberAnimation {
                property: "opacity"
                from: 0
                to: 1
                duration: Utils.animationSpeed
                easing.type: Easing.InOutQuart
            }
            NumberAnimation {
                property: "height"
                from: 0
                to: root.implicitHeight
                duration: Utils.animationSpeed
                easing.type: Easing.OutQuart
            }
            NumberAnimation {
                property: "y"
                from: root.y - root.implicitHeight / 2
                to: root.y
                duration: Utils.animationSpeedMiddle
                easing.type: Easing.OutQuint
            }
        }
    }

    // 不用 CloseOnPressOutside：打开瞬间鼠标在菜单外会一开就关
    closePolicy: Popup.CloseOnReleaseOutside | Popup.CloseOnEscape

    readonly property bool inSpecialMode: lessonsBackend.mode !== "normal"

    MenuItem {
        text: qsTr("设置")
        icon.name: "ic_fluent_settings_20_regular"
        onTriggered: {
            root.close()
            root.settingsRequested()
        }
    }

    MenuSeparator {
        visible: root.inSpecialMode
    }

    MenuItem {
        visible: root.inSpecialMode
        text: {
            if (lessonsBackend.mode === "whiteboard") return qsTr("退出白板模式")
            if (lessonsBackend.mode === "blackboard") return qsTr("退出熄屏模式")
            return qsTr("退出特殊模式")
        }
        icon.name: "ic_fluent_arrow_exit_20_regular"
        onTriggered: {
            lessonsBackend.exitSpecialMode()
        }
    }

    function openAt(x, y) {
        var targetX = x
        var targetY = y

        // 右键在胶囊内→菜单放到下边框下方 5px（特殊模式=顶部课程条）
        var capX, capY, capW
        if (lessonsBackend.mode === "normal") {
            capX = lessonsBackend.uiX
            capY = lessonsBackend.uiY
            capW = lessonsBackend.uiWidth
        } else {
            capX = 4
            capY = 4
            capW = Screen.width - 8
        }
        var capH = 54 * lessonsBackend.scaleFactor
        if (x >= capX && x <= capX + capW && y >= capY && y <= capY + capH) {
            targetY = capY + capH + 5
        }

        var mw = root.width > 0 ? root.width : (root.implicitWidth > 0 ? root.implicitWidth : 80)
        var mh = root.height > 0 ? root.height : (root.implicitHeight > 0 ? root.implicitHeight : 44)

        var sW = Screen.width
        var sH = Screen.height
        if (targetX < 0) targetX = 0
        if (targetX + mw > sW) targetX = Math.max(0, sW - mw)
        if (targetY < 0) targetY = 0
        if (targetY + mh > sH) targetY = Math.max(0, sH - mh)

        root.x = targetX
        root.y = targetY
        // 打开前移除 mask（动画全程可见），并置顶
        lessonsBackend.hideWidgetMask()
        lessonsBackend.holdTopmost()
        root.open()
    }

    onClosed: {
        lessonsBackend.showWidgetMask()
        lessonsBackend.releaseTopmost()
    }
}
