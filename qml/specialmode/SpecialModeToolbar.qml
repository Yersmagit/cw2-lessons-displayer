import QtQuick 2.15
import QtQuick.Window 2.15
import Qt5Compat.GraphicalEffects

// 特殊模式底部工具栏（仅交互智能平板可见）：左退出/切换模式，中选择/笔/橡皮+直线/形状，右翻页。
Item {
    id: root

    // 跟随胶囊实际布局，否则容器 0 尺寸导致内容不可见
    width: capsulesRow.width
    height: root.capsuleH

    signal eraseAllRequested()
    signal requestCloseAllMenus()
    signal dataManagerRequested()

    // 菜单是工具栏子对象，y 取负置于工具栏上方，底部距工具栏 8px，水平居中于按钮
    function positionMenuAbove(menu, anchorItem) {
        menu.visible = true
        var tl = anchorItem.mapToItem(root, 0, 0)
        menu.x = tl.x + anchorItem.width / 2 - menu.width / 2
        menu.y = -menu.height - 8
        if (menu.x < 0) menu.x = 0
        var win = root.Window
        if (win && menu.x + menu.width > win.width) {
            menu.x = Math.max(0, win.width - menu.width)
        }
    }
    function closeMenus() {
        penMenu.visible = false
        eraserMenu.visible = false
        pageListMenu.visible = false
        shapeMenu.visible = false
        lineMenu.visible = false
        solidProjMenu.visible = false
    }
    // 当前线型属于"直线"还是"图形"（决定两颗选中指示器哪颗亮）
    function isLineStyle(id) {
        if (!id) return false
        var a = lessonsBackend.lineStyleItems
        for (var i = 0; i < a.length; i++) if (a[i].id === id) return true
        return false
    }
    function isShapeStyle(id) {
        if (!id) return false
        var a = lessonsBackend.shapeItems
        for (var i = 0; i < a.length; i++) if (a[i].id === id) return true
        // 立体图形也走"形状"这一套：选中时形状指示器同样点亮
        var b = lessonsBackend.solidItems
        if (b) for (var j = 0; j < b.length; j++) if (b[j].id === id) return true
        return false
    }
    // 是否有菜单打开（供 SpecialModeWindow 的菜单外点击关闭层判断）。
    // 故意不含 solidProjMenu：它选定后不自动关，若计入，画底面的首次按下会被关闭层吞掉。
    readonly property bool menusOpen: penMenu.visible || eraserMenu.visible
                                      || pageListMenu.visible || shapeMenu.visible
                                      || lineMenu.visible

    property bool windowVisible: false

    visible: settingsBackend.deviceType === "interactive_panel"
    opacity: windowVisible ? 1 : 0
    Behavior on opacity {
        NumberAnimation { duration: 300; easing.type: Easing.OutCubic }
    }

    readonly property int btnSize: 56
    readonly property int btnIconSize: 24
    readonly property int btnFontSize: 12
    readonly property int capsuleH: 64
    readonly property int capsuleRadius: capsuleH / 2
    readonly property int capsulePad: 4

    // 配色随模式反色（白板浅色/熄屏深色），选中/悬停背景透明度不同
    readonly property bool lightMode: lessonsBackend.mode === "whiteboard"
    readonly property color fgColor: lightMode ? "#E6000000" : "#E6FFFFFF"
    readonly property color capsuleColor: lightMode ? "#BBFFFFFF" : "#BB0A0A0A"
    readonly property color hoverColor: lightMode ? "#0A000000" : "#20FFFFFF"
    readonly property color pressedColor: lightMode ? "#10000000" : "#28FFFFFF"
    readonly property color selectedColor: lightMode ? "#10000000" : "#28FFFFFF"
    readonly property color dividerColor: lightMode ? "#30000000" : "#33FFFFFF"

    // 拦住工具栏区域的点击，避免漏到画布误绘，并关闭已打开的菜单
    MouseArea {
        anchors.fill: parent
        acceptedButtons: Qt.LeftButton | Qt.RightButton
        z: -1
        onClicked: {
            root.closeMenus()
            root.requestCloseAllMenus()
        }
    }

    Row {
        id: capsulesRow
        anchors.centerIn: parent
        spacing: 16
        Item {
            width: leftRow.width + root.capsulePad * 2
            height: root.capsuleH
            DropShadow {
                anchors.fill: parent
                source: leftCapsule
                radius: 20
                samples: 40
                color: "#22000000"
                transparentBorder: true
            }
            Rectangle {
                id: leftCapsule
                anchors.fill: parent
                radius: root.capsuleRadius
                color: root.capsuleColor
                border.width: 1
                border.color: "#33FFFFFF"
                Behavior on color { ColorAnimation { duration: 150 } }

                Row {
                    id: leftRow
                    anchors.centerIn: parent
                    spacing: 2
                    CircleToolButton {
                        label: "退出"
                        iconName: "ic_fluent_arrow_exit_20_regular"
                        fg: root.fgColor
                        bgHover: root.hoverColor
                        bgPressed: root.pressedColor
                        btnSize: root.btnSize
                        iconSize: root.btnIconSize
                        fontSize: root.btnFontSize
                        onClicked: {
                            root.closeMenus()
                            lessonsBackend.exitSpecialMode()
                        }
                    }
                    CircleToolButton {
                        objectName: "modeBtn"
                        label: lessonsBackend.mode === "whiteboard" ? "黑板" : "白板"
                        iconName: lessonsBackend.mode === "whiteboard"
                                  ? "ic_fluent_weather_moon_20_regular"
                                  : "ic_fluent_weather_sunny_20_regular"
                        fg: root.fgColor
                        bgHover: root.hoverColor
                        bgPressed: root.pressedColor
                        btnSize: root.btnSize
                        iconSize: root.btnIconSize
                        fontSize: root.btnFontSize
                        onClicked: {
                            root.closeMenus()
                            if (lessonsBackend.mode === "whiteboard")
                                lessonsBackend.enterBlackboard()
                            else
                                lessonsBackend.enterWhiteboard()
                        }
                    }
                    CircleToolButton {
                        objectName: "dataManagerBtn"
                        label: "文件管理"
                        iconName: "ic_fluent_text_bullet_list_20_regular"
                        fg: root.fgColor
                        bgHover: root.hoverColor
                        bgPressed: root.pressedColor
                        btnSize: root.btnSize
                        iconSize: root.btnIconSize
                        fontSize: root.btnFontSize
                        onClicked: {
                            root.closeMenus()
                            root.dataManagerRequested()
                        }
                    }
                }
            }
        }

        Item {
            width: middleRow.width + root.capsulePad * 2
            height: root.capsuleH
            DropShadow {
                anchors.fill: parent
                source: segCapsule
                radius: 20
                samples: 40
                color: "#22000000"
                transparentBorder: true
            }
            Rectangle {
                id: segCapsule
                objectName: "segCapsule"
                property int segIndex: 0  // 0=选择 1=笔 2=橡皮
                anchors.fill: parent
                radius: root.capsuleRadius
                color: root.capsuleColor
                border.width: 1
                border.color: "#33FFFFFF"
                Behavior on color { ColorAnimation { duration: 150 } }

                Row {
                    id: middleRow
                    anchors.centerIn: parent
                    spacing: 0

                    Item {
                        id: segArea
                        width: segRow.width
                        height: root.btnSize

                        // 切换时平移；形状工具激活时原地渐隐（形状胶囊有独立指示器）
                        Rectangle {
                            id: segIndicator
                            objectName: "segIndicator"
                            width: root.btnSize
                            height: root.btnSize
                            radius: width / 2
                            color: root.selectedColor
                            opacity: lessonsBackend.activeTool === 3 ? 0 : 1
                            Behavior on opacity { NumberAnimation { duration: 150; easing.type: Easing.OutCubic } }
                            Behavior on color { ColorAnimation { duration: 150 } }
                            x: segRow.x + (segCapsule.segIndex === 0 ? segSelectBtn.x
                                              : segCapsule.segIndex === 1 ? segPenBtn.x : segEraserBtn.x)
                            Behavior on x { NumberAnimation { duration: 160; easing.type: Easing.OutCubic } }
                        }

                        Row {
                            id: segRow
                            spacing: 2
                            CircleToolButton {
                                id: segSelectBtn
                                objectName: "segSelectBtn"
                                label: "选择"
                                iconName: "ic_fluent_cursor_20_regular"
                                hoverFade: true
                                fg: root.fgColor
                                bgHover: root.hoverColor
                                bgPressed: root.pressedColor
                                btnSize: root.btnSize
                                iconSize: root.btnIconSize
                                fontSize: root.btnFontSize
                                onClicked: {
                                    root.closeMenus()
                                    segCapsule.segIndex = 0
                                    lessonsBackend.setActiveTool(0)
                                    root.requestCloseAllMenus()
                                }
                            }
                            CircleToolButton {
                                id: segPenBtn
                                objectName: "segPenBtn"
                                label: "笔"
                                iconName: "ic_fluent_pen_20_regular"
                                hoverFade: true
                                acceptRightClick: true
                                fg: root.fgColor
                                bgHover: root.hoverColor
                                bgPressed: root.pressedColor
                                btnSize: root.btnSize
                                iconSize: root.btnIconSize
                                fontSize: root.btnFontSize
                                // ⚠️ 须同时看 activeTool：形状工具(3)期间 segIndex 仍留旧值，箭头应隐藏
                                showExpandIndicator: (segCapsule.segIndex === 1
                                                      && lessonsBackend.activeTool === 1)
                                                     || penMenu.visible
                                expandIndicatorRotated: penMenu.visible
                                onClicked: {
                                    if (segCapsule.segIndex === 1
                                            && lessonsBackend.activeTool === 1) {
                                        if (penMenu.visible) root.closeMenus()
                                        else root.positionMenuAbove(penMenu, segPenBtn)
                                    } else {
                                        segCapsule.segIndex = 1
                                        lessonsBackend.setActiveTool(1)
                                        root.closeMenus()
                                    }
                                }
                                onRightClicked: {
                                    if (penMenu.visible) root.closeMenus()
                                    else root.positionMenuAbove(penMenu, segPenBtn)
                                }
                            }
                            CircleToolButton {
                                id: segEraserBtn
                                objectName: "segEraserBtn"
                                label: "橡皮"
                                iconName: "ic_fluent_eraser_20_regular"
                                hoverFade: true
                                acceptRightClick: true
                                fg: root.fgColor
                                bgHover: root.hoverColor
                                bgPressed: root.pressedColor
                                btnSize: root.btnSize
                                iconSize: root.btnIconSize
                                fontSize: root.btnFontSize
                                // 同笔：形状工具激活时橡皮未被选中，箭头隐藏，再点直接选中橡皮
                                showExpandIndicator: (segCapsule.segIndex === 2
                                                      && lessonsBackend.activeTool === 2)
                                                     || eraserMenu.visible
                                expandIndicatorRotated: eraserMenu.visible
                                onClicked: {
                                    if (segCapsule.segIndex === 2
                                            && lessonsBackend.activeTool === 2) {
                                        if (eraserMenu.visible) root.closeMenus()
                                        else root.positionMenuAbove(eraserMenu, segEraserBtn)
                                    } else {
                                        segCapsule.segIndex = 2
                                        lessonsBackend.setActiveTool(2)
                                        root.closeMenus()
                                    }
                                }
                                onRightClicked: {
                                    if (eraserMenu.visible) root.closeMenus()
                                    else root.positionMenuAbove(eraserMenu, segEraserBtn)
                                }
                            }
                        }
                    }

                    Item { width: 4; height: 1 }

                    Rectangle {
                        width: 1
                        height: root.capsuleH - 24
                        color: root.dividerColor
                        Behavior on color { ColorAnimation { duration: 150 } }
                        anchors.verticalCenter: parent.verticalCenter
                    }

                    Item { width: 4; height: 1 }

                    // 撤销按钮独立于分段选择器；无可撤销操作时半透明
                    CircleToolButton {
                        objectName: "undoBtn"
                        label: "撤销"
                        iconName: "ic_fluent_arrow_undo_20_regular"
                        fg: root.fgColor
                        bgHover: root.hoverColor
                        bgPressed: root.pressedColor
                        btnSize: root.btnSize
                        iconSize: root.btnIconSize
                        fontSize: root.btnFontSize
                        opacity: whiteboardBackend.canUndo ? 1.0 : 0.35
                        Behavior on opacity { NumberAnimation { duration: 120 } }
                        onClicked: {
                            root.closeMenus()
                            whiteboardBackend.undo()
                        }
                    }
                }
            }
        }

        // 直线/形状两颗按钮各有独立选中指示器（不参与中胶囊平移），画完自动回退
        Item {
            width: shapeRow.width + root.capsulePad * 2
            height: root.capsuleH
            DropShadow {
                anchors.fill: parent
                source: shapeCapsule
                radius: 20
                samples: 40
                color: "#22000000"
                transparentBorder: true
            }
            Rectangle {
                id: shapeCapsule
                anchors.fill: parent
                radius: root.capsuleRadius
                color: root.capsuleColor
                border.width: 1
                border.color: "#33FFFFFF"
                Behavior on color { ColorAnimation { duration: 150 } }

                Row {
                    id: shapeRow
                    anchors.centerIn: parent
                    spacing: 2
                    Item {
                        width: root.btnSize
                        height: root.btnSize
                        Rectangle {
                            objectName: "lineIndicator"
                            anchors.fill: parent
                            radius: width / 2
                            color: root.selectedColor
                            opacity: (lessonsBackend.activeTool === 3
                                      && root.isLineStyle(lessonsBackend.lineStyle)) ? 1 : 0
                            Behavior on opacity { NumberAnimation { duration: 150; easing.type: Easing.OutCubic } }
                            Behavior on color { ColorAnimation { duration: 150 } }
                        }
                        CircleToolButton {
                            id: lineBtn
                            objectName: "lineBtn"
                            label: "直线"
                            iconName: "ic_fluent_line_20_regular"
                            fg: root.fgColor
                            bgHover: root.hoverColor
                            bgPressed: root.pressedColor
                            btnSize: root.btnSize
                            iconSize: root.btnIconSize
                            fontSize: root.btnFontSize
                            showExpandIndicator: lineMenu.visible
                            expandIndicatorRotated: lineMenu.visible
                            onClicked: {
                                if (lineMenu.visible) {
                                    root.closeMenus()
                                } else {
                                    root.closeMenus()
                                    root.positionMenuAbove(lineMenu, lineBtn)
                                }
                            }
                        }
                    }
                    Item {
                        width: root.btnSize
                        height: root.btnSize
                        Rectangle {
                            objectName: "shapeIndicator"
                            anchors.fill: parent
                            radius: width / 2
                            color: root.selectedColor
                            opacity: (lessonsBackend.activeTool === 3
                                      && root.isShapeStyle(lessonsBackend.lineStyle)) ? 1 : 0
                            Behavior on opacity { NumberAnimation { duration: 150; easing.type: Easing.OutCubic } }
                            Behavior on color { ColorAnimation { duration: 150 } }
                        }
                        CircleToolButton {
                            id: shapeBtn
                            objectName: "shapeBtn"
                            label: "形状"
                            iconName: "ic_fluent_shapes_20_regular"
                            fg: root.fgColor
                            bgHover: root.hoverColor
                            bgPressed: root.pressedColor
                            btnSize: root.btnSize
                            iconSize: root.btnIconSize
                            fontSize: root.btnFontSize
                            showExpandIndicator: shapeMenu.visible || solidProjMenu.visible
                            expandIndicatorRotated: shapeMenu.visible || solidProjMenu.visible
                            onClicked: {
                                if (shapeMenu.visible || solidProjMenu.visible) {
                                    root.closeMenus()
                                } else {
                                    root.closeMenus()
                                    root.positionMenuAbove(shapeMenu, shapeBtn)
                                }
                            }
                        }
                    }
                }
            }
        }

        // 右胶囊：翻页/加页
        Item {
            width: rightRow.width + root.capsulePad * 2
            height: root.capsuleH
            DropShadow {
                anchors.fill: parent
                source: rightCapsule
                radius: 20
                samples: 40
                color: "#22000000"
                transparentBorder: true
            }
            Rectangle {
                id: rightCapsule
                anchors.fill: parent
                radius: root.capsuleRadius
                color: root.capsuleColor
                border.width: 1
                border.color: "#33FFFFFF"
                Behavior on color { ColorAnimation { duration: 150 } }

                Row {
                    id: rightRow
                    anchors.centerIn: parent
                    spacing: 2
                    CircleToolButton {
                        objectName: "pagePrevBtn"
                        label: "上一页"
                        iconName: "ic_fluent_chevron_left_20_regular"
                        fg: root.fgColor
                        bgHover: root.hoverColor
                        bgPressed: root.pressedColor
                        btnSize: root.btnSize
                        iconSize: root.btnIconSize
                        fontSize: root.btnFontSize
                        enabled: whiteboardBackend.canGoPrev
                        opacity: whiteboardBackend.canGoPrev ? 1.0 : 0.35
                        Behavior on opacity { NumberAnimation { duration: 120 } }
                        onClicked: {
                            root.closeMenus()
                            whiteboardBackend.prevPage()
                        }
                    }
                    // 点击页码弹出页面列表（缩略图/删除/切页）
                    Item {
                        id: pageIndicator
                        objectName: "pageIndicator"
                        width: root.btnSize
                        height: root.btnSize
                        readonly property real _piRowH: root.btnFontSize * 1.2  // 行高近似（两行锚定）
                        Rectangle {
                            anchors.fill: parent
                            radius: width / 2
                            color: pageMa.pressed ? root.pressedColor
                                 : (pageMa.containsMouse ? root.hoverColor : "transparent")
                            Behavior on color { ColorAnimation { duration: 120 } }
                        }
                        // 两行布局对齐 CircleToolButton：垂直居中 +1px、行距 2；
                        // 文字 y:-3 补偿首行字高差。
                        Column {
                            anchors.horizontalCenter: parent.horizontalCenter
                            anchors.verticalCenter: parent.verticalCenter
                            anchors.verticalCenterOffset: 1
                            spacing: 2
                            Item {
                                width: root.btnSize
                                height: root.btnIconSize
                                Text {
                                    y: -3
                                    anchors.horizontalCenter: parent.horizontalCenter
                                    width: root.btnSize
                                    height: root.btnIconSize
                                    verticalAlignment: Text.AlignVCenter
                                    horizontalAlignment: Text.AlignHCenter
                                    text: (whiteboardBackend.currentPage + 1) + " / " + whiteboardBackend.pageCount
                                    color: root.fgColor
                                    Behavior on color { ColorAnimation { duration: 150 } }
                                    font.family: Qt.application.font.family
                                    font.pixelSize: 15
                                    font.bold: true
                                }
                            }
                            Item {
                                width: root.btnSize
                                height: pageIndicator._piRowH
                                Text {
                                    y: -3
                                    anchors.horizontalCenter: parent.horizontalCenter
                                    text: "页码"
                                    color: root.fgColor
                                    Behavior on color { ColorAnimation { duration: 150 } }
                                    font.family: Qt.application.font.family
                                    font.pixelSize: root.btnFontSize
                                }
                            }
                        }
                        MouseArea {
                            id: pageMa
                            anchors.fill: parent
                            hoverEnabled: true
                            onClicked: {
                                if (pageListMenu.visible) root.closeMenus()
                                else root.positionMenuAbove(pageListMenu, pageIndicator)
                            }
                        }
                    }
                    CircleToolButton {
                        objectName: "pageNextBtn"
                        readonly property bool onLastPage: whiteboardBackend.currentPage === whiteboardBackend.pageCount - 1
                        label: onLastPage ? "加页" : "下一页"
                        iconName: onLastPage ? "ic_fluent_add_20_regular" : "ic_fluent_chevron_right_20_regular"
                        fg: root.fgColor
                        bgHover: root.hoverColor
                        bgPressed: root.pressedColor
                        btnSize: root.btnSize
                        iconSize: root.btnIconSize
                        fontSize: root.btnFontSize
                        enabled: onLastPage ? whiteboardBackend.canAddPage : whiteboardBackend.canGoNext
                        opacity: enabled ? 1.0 : 0.35
                        Behavior on opacity { NumberAnimation { duration: 120 } }
                        onClicked: {
                            root.closeMenus()
                            if (onLastPage) whiteboardBackend.addPage()
                            else whiteboardBackend.nextPage()
                        }
                    }
                }
            }
        }
    }

    // 笔菜单：粗细 + 颜色；显示由工具栏 visible/x/y 控制
    PenMenu {
        id: penMenu
        objectName: "penMenu"
        z: 2000
        visible: false
        onWidthSelected: (w) => lessonsBackend.setPenWidth(w)
        onColorSelected: (c) => lessonsBackend.setPenColor(c)
    }

    // 擦除菜单：滑块拖到最右触发清屏，滑块由组件内部复位
    EraserMenu {
        id: eraserMenu
        objectName: "eraserMenu"
        z: 2000
        visible: false
        onEraseAllRequested: {
            root.eraseAllRequested()
            root.closeMenus()
        }
    }

    // 直线菜单：选中线型后切形状工具，画完一条自动回退
    LineMenu {
        id: lineMenu
        objectName: "lineMenu"
        z: 2000
        visible: false
        onLineSelected: (style) => {
            lessonsBackend.setLineStyle(style)
            root.closeMenus()
            root.requestCloseAllMenus()
        }
    }

    // 形状菜单：平面图形 / 立体图形 / 坐标系
    ShapeMenu {
        id: shapeMenu
        objectName: "shapeMenu"
        z: 2000
        visible: false
        onLineSelected: (style) => {
            lessonsBackend.setLineStyle(style)
            root.closeMenus()
            root.requestCloseAllMenus()
            // 可测画方式的图形（圆柱/圆锥）→ 每次重置为正等测并弹出测画方式菜单；
            // 该菜单选定后不关，开始画底面时由 closeMenus 关闭。
            if (whiteboardBackend.solidProjChoosable(style)) {
                whiteboardBackend.setSolidProjMode("iso")
                solidProjMenu.figureKind = style
                root.positionMenuAbove(solidProjMenu, shapeBtn)
            }
        }
    }

    // 测画方式菜单：由选中可测画方式的立体图形弹出
    SolidProjMenu {
        id: solidProjMenu
        objectName: "solidProjMenu"
        z: 2000
        visible: false
        onProjSelected: (mode) => whiteboardBackend.setSolidProjMode(mode)
    }

    // 页面列表菜单：点击页码指示器弹出
    PageListMenu {
        id: pageListMenu
        objectName: "pageListMenu"
        z: 2000
        visible: false
        // 删/加页会改菜单高度 → 可见时重新贴住工具栏顶部
        onHeightChanged: {
            if (pageListMenu.visible) root.positionMenuAbove(pageListMenu, pageIndicator)
        }
    }
}
