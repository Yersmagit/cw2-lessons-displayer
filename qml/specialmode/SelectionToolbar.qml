import QtQuick 2.15
import Qt5Compat.GraphicalEffects

// 选中笔迹的浮动工具栏（z1001）：外观/层级同底部工具栏；位置在选中矩形下方，越界则贴底并水平夹紧。
// "克隆/删除/粗细/颜色"四项，选中全是形状线时多"线型"；二级菜单由 SelectionMenu 弹出。
Item {
    id: root
    objectName: "selectionToolbar"

    readonly property bool lightMode: lessonsBackend.mode === "whiteboard"
    readonly property color fgColor: lightMode ? "#E6000000" : "#E6FFFFFF"
    readonly property color capsuleColor: lightMode ? "#BBFFFFFF" : "#BB0A0A0A"
    readonly property color hoverColor: lightMode ? "#0A000000" : "#20FFFFFF"
    readonly property color pressedColor: lightMode ? "#10000000" : "#28FFFFFF"
    readonly property int btnSize: 52
    readonly property int btnIconSize: 22
    readonly property int btnFontSize: 12
    readonly property int capsulePad: 4
    // 胶囊高 = btnSize + 上下各一个 capsulePad，保证按钮上边距 = 侧边距（同底部工具栏）。
    readonly property int capsuleH: root.btnSize + root.capsulePad * 2
    readonly property int capsuleRadius: capsuleH / 2

    visible: whiteboardBackend.hasSelection && lessonsBackend.activeTool === 0

    width: row.width + root.capsulePad * 2
    height: root.capsuleH

    DropShadow {
        anchors.fill: parent
        source: bgRect
        radius: 20
        samples: 40
        color: "#22000000"
        transparentBorder: true
    }
    Rectangle {
        id: bgRect
        anchors.fill: parent
        radius: root.capsuleRadius
        color: root.capsuleColor
        border.width: 1
        border.color: "#33FFFFFF"
    }
    Row {
        id: row
        anchors.centerIn: parent
        spacing: 2
        CircleToolButton {
            objectName: "selCloneBtn"
            label: "克隆"
            iconName: "ic_fluent_copy_20_regular"
            fg: root.fgColor
            bgHover: root.hoverColor
            bgPressed: root.pressedColor
            btnSize: root.btnSize
            iconSize: root.btnIconSize
            fontSize: root.btnFontSize
            onClicked: {
                root.closeMenus()
                whiteboardBackend.cloneSelection()
            }
        }
        CircleToolButton {
            objectName: "selDeleteBtn"
            label: "删除"
            iconName: "ic_fluent_delete_20_regular"
            fg: root.fgColor
            bgHover: root.hoverColor
            bgPressed: root.pressedColor
            btnSize: root.btnSize
            iconSize: root.btnIconSize
            fontSize: root.btnFontSize
            onClicked: {
                root.closeMenus()
                whiteboardBackend.deleteSelection()
            }
        }
        CircleToolButton {
            objectName: "selWidthBtn"
            label: "粗细"
            iconName: "ic_fluent_line_20_regular"
            fg: root.fgColor
            bgHover: root.hoverColor
            bgPressed: root.pressedColor
            btnSize: root.btnSize
            iconSize: root.btnIconSize
            fontSize: root.btnFontSize
            onClicked: root.toggleMenu(widthMenu, this)
        }
        CircleToolButton {
            objectName: "selColorBtn"
            label: "颜色"
            iconName: "ic_fluent_color_20_regular"
            fg: root.fgColor
            bgHover: root.hoverColor
            bgPressed: root.pressedColor
            btnSize: root.btnSize
            iconSize: root.btnIconSize
            fontSize: root.btnFontSize
            onClicked: root.toggleMenu(colorMenu, this)
        }
        CircleToolButton {
            objectName: "selLineStyleBtn"
            label: "线型"
            iconName: "ic_fluent_line_style_20_regular"
            // 仅选中全是形状线时出现（手绘无线型）；隐藏时宽归零以免占 Row 空间。
            visible: whiteboardBackend.selectionLineHandles.length > 0
            width: visible ? root.btnSize : 0
            fg: root.fgColor
            bgHover: root.hoverColor
            bgPressed: root.pressedColor
            btnSize: root.btnSize
            iconSize: root.btnIconSize
            fontSize: root.btnFontSize
            onClicked: root.toggleMenu(lineStyleMenu, this)
        }
    }

    // 二级菜单：自绘置顶子对象，由 showMenu 定位
    SelectionMenu {
        id: widthMenu
        objectName: "widthMenu"
        kind: "width"
        title: "粗细"
        selectedWidth: whiteboardBackend.selectionWidth
        selectedColor: whiteboardBackend.selectionColor
        z: 2000
        visible: false
        onWidthSelected: (w) => whiteboardBackend.setSelectionWidth(w)
    }
    SelectionMenu {
        id: colorMenu
        objectName: "colorMenu"
        kind: "color"
        title: "颜色"
        selectedWidth: whiteboardBackend.selectionWidth
        selectedColor: whiteboardBackend.selectionColor
        z: 2000
        visible: false
        onColorSelected: (c) => whiteboardBackend.setSelectionColor(c)
    }
    SelectionMenu {
        id: lineStyleMenu
        objectName: "lineStyleMenu"
        kind: "linestyle"
        title: "线型"
        selectedWidth: whiteboardBackend.selectionWidth
        selectedColor: whiteboardBackend.selectionColor
        z: 2000
        visible: false
        onLineStyleSelected: (sid) => whiteboardBackend.setSelectionLineStyle(sid)
    }

    function toggleMenu(menu, btn) {
        if (menu.visible) { closeMenus(); return }
        closeMenus()
        showMenu(menu, btn)
    }
    // 二级菜单优先在按钮上方，全局 y<0 时改到下方；x 夹在窗口内。
    function showMenu(menu, btn) {
        menu.visible = true
        var tl = btn.mapToItem(root, 0, 0)
        menu.x = tl.x + btn.width / 2 - menu.width / 2
        var winW = root.parent ? root.parent.width : 0
        menu.x = Math.max(-root.x, Math.min(winW - root.x - menu.width, menu.x))
        var yAboveGlobal = root.y + tl.y - menu.height - 8
        if (yAboveGlobal >= 0) menu.y = tl.y - menu.height - 8
        else menu.y = tl.y + btn.height + 8
    }
    function closeMenus() {
        widthMenu.visible = false
        colorMenu.visible = false
        lineStyleMenu.visible = false
    }
    readonly property bool menusOpen: widthMenu.visible || colorMenu.visible
                                      || lineStyleMenu.visible

    // 位置：在选中矩形下方弹出，下方放不下则贴屏幕底；水平夹在窗口内。
    function reposition() {
        var r = whiteboardBackend.selectionRect
        if (!r || r.length < 4) return
        var winW = root.parent ? root.parent.width : 0
        var winH = root.parent ? root.parent.height : 0
        var cx = r[0] + r[2] / 2
        var y = r[1] + r[3] + 8
        if (y + root.height > winH)
            y = winH - root.height
        if (y < 0) y = 0
        root.y = y
        root.x = Math.max(0, Math.min(winW - root.width, cx - root.width / 2))
    }
    Connections {
        target: whiteboardBackend
        function onSelectionChanged() { root.reposition() }
    }
    Connections {
        target: lessonsBackend
        function onActiveToolChanged() { root.reposition() }
    }
    // 隐藏时必须关掉二级菜单，否则其仍占用菜单关闭层。
    onVisibleChanged: {
        if (visible) reposition()
        else closeMenus()
    }
    // Row 宽度在布局抛光后才更新；首次定位若早于宽度更新会按旧宽度偏右，故宽度一变重新夹 x。
    onWidthChanged: if (visible) reposition()
    Component.onCompleted: reposition()
}
