import QtQuick 2.15
import RinUI
import QtQuick.Window 2.15

// QtQuick.Window 必须在 RinUI 之后 import，否则根 Window 会被解析为 RinUI 的 Window（带系统控件与纯色底）
Window {
    id: root
    visible: false

    // 迷你模式（一般模式）：视觉 ×0.7、锚点贴合停靠边；“迷你模式时隐藏”走 opacity 渐隐。特殊模式恒 1。
    readonly property bool normalMiniMode: lessonsBackend.mode === "normal" && lessonsBackend.miniMode
    readonly property real miniHideFactor: (root.normalMiniMode && settingsBackend.hideInMiniMode) ? 0.0 : 1.0
    readonly property real miniScaleFactor: root.normalMiniMode ? 0.7 : 1.0
    // 一般模式高度主动少 6px：主程序 AutoHideTask 以 2px 容差判定“窗口盖满屏幕即全屏”，
    // 否则整屏透明浮层在显示右键菜单/设置页时会触发“全屏时隐藏小组件”。
    // 只收高度不收宽度：右键与模态遮罩仍覆盖全宽，胶囊底部至少留 14px 不会被裁。
    readonly property int autoHideGuardInset: lessonsBackend.mode === "normal" ? 6 : 0

    // 特殊模式/浮层置顶；正常模式按图层策略
    flags: {
        var baseFlags = Qt.FramelessWindowHint | Qt.Tool;
        // 悬停渐隐生效时主窗口整窗透明输入（按钮点击由 HoverInputWindow 承接）。
        // 必须放在本绑定里：Python setFlag 后绑定重新求值会清掉不在返回值里的标志。
        if (lessonsBackend.mode === "normal" && lessonsBackend.hoverFade
                && !lessonsBackend.settingsDialogOpen)
            baseFlags |= Qt.WindowTransparentForInput;
        if (lessonsBackend.mode !== "normal" || lessonsBackend.popupOpen) {
            return baseFlags | Qt.WindowStaysOnTopHint;
        }
        if (lessonsBackend.layerTopmost) {
            return baseFlags | Qt.WindowStaysOnTopHint;
        }
        if (lessonsBackend.layerBottommost) {
            return baseFlags | Qt.WindowStaysOnBottomHint;
        }
        return baseFlags;
    }
    color: "transparent"

    // visible:false 时必须 Hidden，避免启动即显示
    visibility: {
        if (!visible)
            return Window.Hidden
        return lessonsBackend.mode !== "normal" ? Window.FullScreen : Window.Windowed
    }

    x: 0
    y: 0
    width: Screen.width
    height: Screen.height - root.autoHideGuardInset

    Rectangle {
        id: backgroundLayer
        anchors.fill: parent
        color: lessonsBackend.mode === "whiteboard" ? "white" : (lessonsBackend.mode === "blackboard" ? "black" : "transparent")
        opacity: lessonsBackend.mode === "normal" ? 0 : 1
        z: 0

        Behavior on color {
            ColorAnimation { duration: 400; easing.type: Easing.OutCubic }
        }
        Behavior on opacity {
            NumberAnimation { duration: 400; easing.type: Easing.OutCubic }
        }
    }

    Loader {
        id: uiLoader
        objectName: "uiLoader"
        source: "LessonsDisplay.qml"
        asynchronous: false
        // 特殊模式宽度须用 root.width（parent 为 contentItem，隐藏时宽度可能为 0 导致布局错乱）
        x: lessonsBackend.mode === "normal" ? lessonsBackend.uiX : 4
        y: lessonsBackend.mode === "normal" ? lessonsBackend.uiY : 4
        // 迷你模式源宽 ×1/0.7 抵消 scale 0.7，视觉条宽恒 = 小组件总宽
        width: lessonsBackend.mode === "normal"
            ? (root.normalMiniMode ? Math.round(lessonsBackend.uiWidth / 0.7) : lessonsBackend.uiWidth)
            : root.width - 8
        height: 54 * lessonsBackend.scaleFactor
        // 特殊模式恒不透明（贴边隐藏动画可能把 uiOpacity 置 0）；一般模式才跟随后端
        opacity: lessonsBackend.mode === "normal"
            ? lessonsBackend.uiOpacity * root.miniHideFactor : 1
        scale: root.miniScaleFactor
        // 缩放锚点：X 恒左缘；Y 依停靠边贴合
        transformOrigin: {
            if (!lessonsBackend.miniMode || lessonsBackend.mode !== "normal")
                return Item.Center
            var a = lessonsBackend.anchorPoint
            if (a.indexOf("bottom") >= 0) return Item.BottomLeft
            if (a.indexOf("top") >= 0) return Item.TopLeft
            return Item.Left
        }
        z: 1

        Behavior on x {
            id: xBehavior
            NumberAnimation {
                id: xAnim
                duration: 400
                easing.type: Easing.OutQuint
                onStopped: root.onTranslateAnimStopped()
            }
        }
        Behavior on y {
            id: yBehavior
            NumberAnimation {
                id: yAnim
                duration: 400
                easing.type: Easing.OutQuint
                onStopped: root.onTranslateAnimStopped()
            }
        }
        Behavior on width { NumberAnimation { duration: 400; easing.type: Easing.OutQuint } }
        Behavior on height { NumberAnimation { duration: 400; easing.type: Easing.OutQuint } }
        Behavior on scale { NumberAnimation { duration: 300; easing.type: Easing.OutCubic } }
        Behavior on opacity { NumberAnimation { duration: 400; easing.type: Easing.OutCubic } }

        onStatusChanged: {
            console.log("Loader status changed:", status)
            if (status === Loader.Ready) {
                console.log("Loader ready, item:", item)
                root.uiReady()
            } else if (status === Loader.Error) {
                console.log("Loader error:", errorString())
                root.uiReady()
            }
        }
    }

    function onTranslateAnimStopped() {
        lessonsBackend.endTranslateAnim()
    }

    function checkLoader() {
        if (uiLoader.status === Loader.Ready) {
            root.uiReady()
        } else if (uiLoader.status === Loader.Error) {
            console.log("Loader error:", uiLoader.errorString())
            root.uiReady()
        } else {
            Qt.callLater(checkLoader)
        }
    }

    Component.onCompleted: {
        console.log("FullScreenWindow completed")
        root.syncRinuiTheme()
        Qt.callLater(checkLoader)
    }

    // 插件深浅色同步到 RinUI 主题（normal 随系统）
    function syncRinuiTheme() {
        var dark = lessonsBackend.mode === "whiteboard" ? false
            : lessonsBackend.mode === "blackboard" ? true
            : lessonsBackend.isDarkTheme
        Theme.currentTheme = dark ? Theme.dark : Theme.light
    }

    Connections {
        target: lessonsBackend
        function onModeChanged() { root.syncRinuiTheme() }
        function onThemeChanged() { root.syncRinuiTheme() }
    }

    Timer {
        id: specialAnimTimer
        interval: 400
        running: lessonsBackend.mode !== "normal"
        repeat: false
        onTriggered: root.specialAnimationFinished()
    }

    signal uiReady()
    signal specialAnimationFinished()

    RightClickMenu {
        id: widgetMenu
        onSettingsRequested: settingsDialog.openDialog()
    }

    MouseArea {
        id: rightClickArea
        anchors.fill: parent
        acceptedButtons: Qt.RightButton
        propagateComposedEvents: true
        z: 999
        property bool pressWhileOpen: false
        onPressed: {
            if (widgetMenu.opened) {
                pressWhileOpen = true
            }
        }
        onClicked: (mouse) => {
            if (widgetMenu.opened) {
                widgetMenu.close()
            } else if (!pressWhileOpen) {
                widgetMenu.openAt(mouse.x, mouse.y)
            }
            pressWhileOpen = false
        }
    }

    // 模态遮罩在 Overlay 层；打开时禁用 mask，否则被裁剪
    SettingsDialog {
        id: settingsDialog
    }
}
