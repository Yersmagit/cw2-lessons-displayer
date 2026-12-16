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

    // 菜单打开期间占用窗口 mask/置顶；同一实例只占一份，避免 open/closed 未严格配对时引用计数泄漏
    property bool overlayHeld: false
    // 上次关闭时刻：Qt 弹出窗在外部按下时就被关掉，主窗口可能只收到 release 又调 openAt
    property double lastClosedAt: 0

    function acquireOverlay() {
        if (overlayHeld) return
        overlayHeld = true
        lessonsBackend.hideWidgetMask()
        lessonsBackend.holdTopmost()
    }

    function releaseOverlay() {
        if (!overlayHeld) return
        overlayHeld = false
        lessonsBackend.showWidgetMask()
        lessonsBackend.releaseTopmost()
    }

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
        // 刚被外部点击关闭：同一次点击的 release 不要再打开（否则全屏右键会反复重开菜单）
        if (Date.now() - lastClosedAt < 300) return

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

        // 用父窗口实际尺寸（一般模式比屏幕少 6px，见 FullScreenWindow.autoHideGuardInset），
        // 否则菜单贴底时会被窗口裁掉 6px。
        var sW = root.parent && root.parent.width > 0 ? root.parent.width : Screen.width
        var sH = root.parent && root.parent.height > 0 ? root.parent.height : Screen.height
        if (targetX < 0) targetX = 0
        if (targetX + mw > sW) targetX = Math.max(0, sW - mw)
        if (targetY < 0) targetY = 0
        if (targetY + mh > sH) targetY = Math.max(0, sH - mh)

        root.x = targetX
        root.y = targetY
        // 打开前移除 mask（动画全程可见），并置顶
        acquireOverlay()
        root.open()
    }

    // 以 visible 而非 onClosed 配对释放：重开同一实例时 closed 可能丢失/乱序
    onVisibleChanged: {
        if (visible) {
            acquireOverlay()
        } else {
            lastClosedAt = Date.now()
            releaseOverlay()
        }
    }
}
