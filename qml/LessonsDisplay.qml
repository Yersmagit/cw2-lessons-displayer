import QtQuick 2.15
import QtQuick.Controls 2.15
import QtQuick.Layouts 1.15
import RinUI

Item {
    id: root
    height: 54 * lessonsBackend.scaleFactor

    // 悬停渐隐（仅一般模式）：非按钮区由 fadeBlock 拦截鼠标，透明度由后端 hoverFadeFactor 驱动。
    readonly property bool hoverFadeActive: lessonsBackend.hoverFade
        && lessonsBackend.mode === "normal"
    opacity: lessonsBackend.hoverFadeFactor
    Behavior on opacity {
        NumberAnimation { duration: 200; easing.type: Easing.OutCubic }
    }

    readonly property bool effectiveDarkTheme: {
        if (lessonsBackend.mode === "whiteboard") return false
        if (lessonsBackend.mode === "blackboard") return true
        return lessonsBackend.isDarkTheme
    }

    // 平板决定顶栏按钮形态与设置页文案
    readonly property bool isInteractivePanel: settingsBackend.deviceType === "interactive_panel"

    // 平板在特殊模式用底部工具栏，无需顶部圆形按钮
    readonly property bool showTopButtons: lessonsBackend.mode === "normal"
        || !root.isInteractivePanel

    readonly property color bgColor: {
        if (lessonsBackend.mode === "whiteboard") {
            return Qt.rgba(255/255, 255/255, 255/255, 1)
        } else if (lessonsBackend.mode === "blackboard") {
            return Qt.rgba(0/255, 0/255, 0/255, 1)
        } else {
            if (effectiveDarkTheme) {
                return Qt.rgba(30/255, 29/255, 34/255, 0.65 * lessonsBackend.bgOpacity)
            } else {
                return Qt.rgba(251/255, 250/255, 255/255, 0.7 * lessonsBackend.bgOpacity)
            }
        }
    }

    readonly property color borderBaseColor: effectiveDarkTheme
        ? Qt.rgba(255/255, 255/255, 255/255, 0.4)
        : Qt.rgba(255/255, 255/255, 255/255, 1)

    // 1px（主程序默认主题）按 scaleFactor 换算
    readonly property real borderWidth: 1 * lessonsBackend.scaleFactor
    readonly property real radius: lessonsBackend.widgetRadius * lessonsBackend.scaleFactor

    Rectangle {
        id: backgroundRect
        anchors.fill: parent
        radius: root.radius
        color: bgColor
        Behavior on color {
            ColorAnimation { duration: 400; easing.type: Easing.OutCubic }
        }
    }

    // 双描边照搬主程序默认主题 Widget.qml（见 CapsuleBorder.qml）
    CapsuleBorder {
        anchors.fill: parent
        z: 1
        visible: lessonsBackend.mode === "normal"
        radius: root.radius
        borderWidth: root.borderWidth
        accentColor: root.borderBaseColor
        opacityFactor: lessonsBackend.bgOpacity
    }

    Row {
        id: contentRow
        anchors.fill: parent
        spacing: 0

        Item { width: 13 * lessonsBackend.scaleFactor; height: parent.height }

        // 换课按钮：打开主程序换课窗口
        RoundButton {
            id: switchButton
            objectName: "topSwitchButton"
            enabled: !lessonsBackend.switching && !lessonsBackend.edgeHiding
            visible: root.showTopButtons
            hoverEnabled: true
            implicitWidth: 30 * lessonsBackend.scaleFactor
            implicitHeight: 30 * lessonsBackend.scaleFactor
            icon.name: "ic_fluent_arrow_swap_20_regular"
            icon.width: 18 * lessonsBackend.scaleFactor
            icon.height: 18 * lessonsBackend.scaleFactor
            anchors.verticalCenter: parent.verticalCenter
            onClicked: {
                lessonsBackend.openClassSwap()
            }
        }

        Item { width: 8 * lessonsBackend.scaleFactor; height: parent.height; visible: root.showTopButtons }

        // 左侧居中空白：内容放得下时把列表夹在中间；放不下时宽度为 0
        Item {
            id: leftSpacer
            height: parent.height
            width: centerSpacerWidth()
        }

        ListView {
            id: lessonsListView
            objectName: "lessonsListView"
            orientation: ListView.Horizontal
            spacing: 5 * lessonsBackend.scaleFactor
            clip: true
            height: (lessonsBackend.mode === "normal" ? 40 : 46) * lessonsBackend.scaleFactor
            anchors.verticalCenter: parent.verticalCenter
            // 视口宽 = 可用宽 - 两侧 spacer；放不下时由列表滚动
            width: availableListViewWidth() - leftSpacer.width - rightSpacer.width

            model: lessonsBackend.displayItems

            // 预实例化全部 delegate，保证 itemAtIndex 几何真实
            displayMarginBeginning: 10000
            displayMarginEnd: 10000

            property bool autoScrollEnabled: true
            property bool userInteracted: false
            property bool hovered: false
            property bool scrollBarVisible: false
            // 防抖：同一目标不重启动画
            property int lastScrollIndex: -1
            property real lastTargetX: -1
            property bool scrollAnimating: false

            // 宽度变化时清锁定并延迟重定位；期间暂隐藏滚动条避免闪动
            onWidthChanged: {
                lastScrollIndex = -1
                lastTargetX = -1
                if (!hovered) scrollBarVisible = false
                Qt.callLater(function() { relayoutScroll() })
            }
            onContentWidthChanged: {
                lastScrollIndex = -1
                lastTargetX = -1
                Qt.callLater(function() { relayoutScroll() })
            }

            // 延迟重定位：放得下归零；放不下无动画对齐高亮课程（动画会抖）
            function relayoutScroll() {
                if (contentWidth <= width) {
                    if (contentX !== 0) contentX = 0
                    return
                }
                if (!autoScrollEnabled) return
                if (scrollAnimation.running) scrollAnimation.stop()
                var targetId = lessonsBackend.currentLessonId || lessonsBackend.nextLessonId
                if (!targetId) return
                var items = lessonsBackend.displayItems
                for (var i = 0; i < items.length; i++) {
                    if (items[i].type === "lesson" && items[i].id === targetId) {
                        var targetX = computeTargetX(i)
                        if (isNaN(targetX) || targetX < 0) return
                        lastScrollIndex = i
                        lastTargetX = targetX
                        if (Math.abs(contentX - targetX) > 1) contentX = targetX
                        break
                    }
                }
            }

            Timer {
                id: hideScrollBarTimer
                interval: 1000
                onTriggered: {
                    lessonsListView.scrollBarVisible = false
                }
            }

            function updateScrollBarVisible(show) {
                if (show) {
                    scrollBarVisible = true
                    hideScrollBarTimer.stop()
                } else {
                    hideScrollBarTimer.restart()
                }
            }

            function pauseAutoScroll() {
                autoScrollEnabled = false
                userInteracted = true
                // 4 秒后恢复自动滚动（统一重启，防永久卡死）
                userInteractionTimer.restart()
            }

            Timer {
                id: userInteractionTimer
                interval: 4000
                onTriggered: {
                    lessonsListView.autoScrollEnabled = true
                    lessonsListView.userInteracted = false
                    if (lessonsListView.contentWidth > lessonsListView.width) {
                        lessonsListView.scrollToCurrentLesson()
                    }
                }
            }

            onMovementStarted: {
                pauseAutoScroll()
                updateScrollBarVisible(true)
                // 拖拽时停掉自动滚动动画，避免抢 contentX
                if (scrollAnimation.running) scrollAnimation.stop()
            }

            onMovementEnded: {
                userInteractionTimer.restart()
            }

            HoverHandler {
                id: listHoverHandler
                acceptedDevices: PointerDevice.Mouse
                onHoveredChanged: {
                    lessonsListView.hovered = hovered
                    if (hovered) {
                        lessonsListView.updateScrollBarVisible(true)
                    } else {
                        lessonsListView.updateScrollBarVisible(false)
                    }
                }
            }

            MouseArea {
                anchors.fill: parent
                acceptedButtons: Qt.NoButton
                propagateComposedEvents: true
                onWheel: (wheel) => {
                    lessonsListView.pauseAutoScroll()
                    userInteractionTimer.restart()
                    lessonsListView.updateScrollBarVisible(true)

                    if (wheel.angleDelta.y !== 0 && lessonsListView.contentWidth > lessonsListView.width) {
                        var step = wheel.angleDelta.y > 0 ? -150 : 150
                        var targetX = lessonsListView.contentX + step
                        targetX = Math.max(0, Math.min(targetX, lessonsListView.contentWidth - lessonsListView.width))
                        if (Math.abs(targetX - lessonsListView.contentX) < 1) return
                        if (scrollAnimation.running) scrollAnimation.stop()
                        scrollAnimation.to = targetX
                        scrollAnimation.start()
                        wheel.accepted = true
                    }
                }
            }

            delegate: Loader {
                id: delegateLoader
                // 暴露 index 供 computeTargetX 定位（也便于测试）
                property int itemIndex: index
                sourceComponent: {
                    if (modelData.type === "separator") {
                        return separatorComponent
                    } else if (modelData.type === "placeholder") {
                        return placeholderComponent
                    } else {
                        return lessonComponent
                    }
                }

                Component {
                    id: lessonComponent
                    Item {
                        id: lessonItem
                        property bool isHighlighted: modelData.id === lessonsBackend.currentLessonId || (lessonsBackend.currentState === 0 && modelData.id === lessonsBackend.nextLessonId)
                        property bool expanded: isHighlighted && lessonsBackend.mode !== "normal"
                        // 折叠宽 = 缩写宽 + 10
                        property real foldedWidth: lessonAbbr.contentWidth + 10 * lessonsBackend.scaleFactor
                        property real expandedWidth: 30 * lessonsBackend.scaleFactor + 8 * lessonsBackend.scaleFactor + lessonFullName.contentWidth + 22 * lessonsBackend.scaleFactor + remainingText.implicitWidth + 20 * lessonsBackend.scaleFactor
                        property real targetWidth: foldedWidth

                        width: targetWidth
                        height: (lessonsBackend.mode === "normal" ? 40 : 46) * lessonsBackend.scaleFactor

                        // 特殊窗口引擎注入 suppressExpandAnim，抑制首次展开动画
                        Behavior on width {
                            enabled: typeof suppressExpandAnim === "undefined" ? true : !suppressExpandAnim
                            NumberAnimation {
                                duration: 400
                                easing.type: Easing.OutCubic
                            }
                        }

                        function updateTargetWidth() {
                            var newWidth = expanded ? expandedWidth : foldedWidth
                            // 0.1px 阈值，微小变化也触发动画
                            if (Math.abs(newWidth - targetWidth) > 0.1) {
                                targetWidth = newWidth
                            }
                        }

                        onExpandedChanged: updateTargetWidth()

                        Connections {
                            target: expanded ? lessonFullName : null
                            function onContentWidthChanged() { updateTargetWidth() }
                        }
                        Connections {
                            target: expanded ? remainingText : null
                            function onContentWidthChanged() { updateTargetWidth() }
                        }
                        Connections {
                            target: expanded ? lessonFullName : null
                            function onImplicitWidthChanged() { updateTargetWidth() }
                        }
                        Connections {
                            target: expanded ? remainingText : null
                            function onImplicitWidthChanged() { updateTargetWidth() }
                        }

                        Component.onCompleted: updateTargetWidth()

                        Rectangle {
                            x: 0
                            y: 0
                            width: parent.width
                            height: parent.height
                            radius: (lessonsBackend.mode === "normal" ? 20 : 23) * lessonsBackend.scaleFactor
                            color: {
                                if (isHighlighted) {
                                    if (lessonsBackend.mode === "normal") {
                                        return modelData.id === lessonsBackend.currentLessonId ? "#e98f83" : "#57c7a5"
                                    } else {
                                        return "transparent"
                                    }
                                }
                                return "transparent"
                            }
                            border.width: {
                                if (isHighlighted && lessonsBackend.mode !== "normal") {
                                    return 2 * lessonsBackend.scaleFactor
                                }
                                return 0
                            }
                            border.color: {
                                if (modelData.id === lessonsBackend.currentLessonId) {
                                    return "#e98f83"
                                } else if (lessonsBackend.currentState === 0 && modelData.id === lessonsBackend.nextLessonId) {
                                    return "#57c7a5"
                                }
                                return "transparent"
                            }
                        }

                        Text {
                            id: lessonAbbr
                            visible: !expanded
                            anchors.centerIn: parent
                            text: modelData.abbr
                            font.pixelSize: 28 * lessonsBackend.scaleFactor
                            font.family: lessonsBackend.fontFamily
                            font.weight: lessonsBackend.fontWeight
                            color: {
                                if (isHighlighted) {
                                    if (lessonsBackend.mode === "normal") {
                                        return "#ffffff"
                                    } else {
                                        return effectiveDarkTheme ? "#ffffff" : "#000000"
                                    }
                                }
                                return effectiveDarkTheme ? "#ffffff" : "#000000"
                            }
                            Behavior on color {
                                ColorAnimation { duration: 400; easing.type: Easing.OutCubic }
                            }
                        }

                        Row {
                            visible: expanded
                            anchors.left: parent.left
                            anchors.leftMargin: 8 * lessonsBackend.scaleFactor
                            anchors.verticalCenter: parent.verticalCenter
                            spacing: 0

                            Icon {
                                id: iconItem
                                width: 30 * lessonsBackend.scaleFactor
                                height: parent.height
                                size: 30 * lessonsBackend.scaleFactor
                                icon: lessonsBackend.currentIcon
                                color: effectiveDarkTheme ? "#ffffff" : "#000000"
                            }

                            Item { width: 8 * lessonsBackend.scaleFactor; height: 1 }

                            Text {
                                id: lessonFullName
                                text: modelData.fullName
                                font.pixelSize: 27 * lessonsBackend.scaleFactor
                                font.family: lessonsBackend.fontFamily
                                font.weight: lessonsBackend.fontWeight
                                color: effectiveDarkTheme ? "#ffffff" : "#000000"
                                anchors.verticalCenter: parent.verticalCenter
                                Behavior on color {
                                    ColorAnimation { duration: 400; easing.type: Easing.OutCubic }
                                }
                            }

                            Item {
                                id: separatorContainer
                                width: 22 * lessonsBackend.scaleFactor
                                height: parent.height
                                Rectangle {
                                    width: 2 * lessonsBackend.scaleFactor
                                    height: 28 * lessonsBackend.scaleFactor
                                    anchors.centerIn: parent
                                    gradient: Gradient {
                                        GradientStop { position: 0.0; color: "transparent" }
                                        GradientStop { position: 0.3; color: effectiveDarkTheme ? Qt.rgba(1,1,1,0.6) : Qt.rgba(0,0,0,0.4) }
                                        GradientStop { position: 0.7; color: effectiveDarkTheme ? Qt.rgba(1,1,1,0.6) : Qt.rgba(0,0,0,0.4) }
                                        GradientStop { position: 1.0; color: "transparent" }
                                    }
                                }
                            }

                            Text {
                                id: remainingText
                                text: lessonsBackend.currentRemainingText
                                font.pixelSize: (lessonsBackend.countdownStyle === "large" ? 25 : 18) * lessonsBackend.scaleFactor
                                font.family: lessonsBackend.fontFamily
                                font.weight: lessonsBackend.fontWeight
                                color: effectiveDarkTheme ? "#ffffff" : "#000000"
                                opacity: lessonsBackend.countdownStyle === "large"
                                    ? (effectiveDarkTheme ? 0.8 : 0.7)
                                    : 1.0
                                verticalAlignment: Text.AlignVCenter
                                height: parent.height
                                Behavior on color {
                                    ColorAnimation { duration: 400; easing.type: Easing.OutCubic }
                                }
                                Behavior on opacity {
                                    NumberAnimation { duration: 200; easing.type: Easing.OutCubic }
                                }
                                onContentWidthChanged: updateTargetWidth()
                                onImplicitWidthChanged: updateTargetWidth()
                            }
                        }
                    }
                }

                Component {
                    id: separatorComponent
                    Item {
                        width: 10 * lessonsBackend.scaleFactor
                        height: (lessonsBackend.mode === "normal" ? 40 : 46) * lessonsBackend.scaleFactor

                        Rectangle {
                            width: 2 * lessonsBackend.scaleFactor
                            height: 32 * lessonsBackend.scaleFactor
                            anchors.centerIn: parent
                            gradient: Gradient {
                                GradientStop { position: 0.0; color: "transparent" }
                                GradientStop { position: 0.4; color: effectiveDarkTheme ? Qt.rgba(1,1,1,0.7) : Qt.rgba(0,0,0,0.5) }
                                GradientStop { position: 0.6; color: effectiveDarkTheme ? Qt.rgba(1,1,1,0.7) : Qt.rgba(0,0,0,0.5) }
                                GradientStop { position: 1.0; color: "transparent" }
                            }
                        }
                    }
                }

                Component {
                    id: placeholderComponent
                    Item {
                        // 固定 Icon 尺寸 + AlignVCenter，缩放时位置稳定
                        width: contentRow.implicitWidth + 20 * lessonsBackend.scaleFactor
                        height: (lessonsBackend.mode === "normal" ? 40 : 46) * lessonsBackend.scaleFactor

                        RowLayout {
                            id: contentRow
                            anchors.centerIn: parent
                            spacing: 8 * lessonsBackend.scaleFactor

                            Icon {
                                Layout.preferredWidth: 24 * lessonsBackend.scaleFactor
                                Layout.preferredHeight: 24 * lessonsBackend.scaleFactor
                                Layout.alignment: Qt.AlignVCenter
                                size: 24 * lessonsBackend.scaleFactor
                                icon: modelData.icon
                                color: effectiveDarkTheme ? "#ffffff" : "#000000"
                            }

                            Text {
                                id: placeholderText
                                text: modelData.text
                                font.pixelSize: 18 * lessonsBackend.scaleFactor
                                font.family: lessonsBackend.fontFamily
                                font.weight: lessonsBackend.fontWeight
                                color: effectiveDarkTheme ? "#ffffff" : "#000000"
                                verticalAlignment: Text.AlignVCenter
                                Layout.alignment: Qt.AlignVCenter
                                Behavior on color {
                                    ColorAnimation { duration: 400; easing.type: Easing.OutCubic }
                                }
                            }
                        }
                    }
                }
            }

            ScrollBar.horizontal: ScrollBar {
                id: hScrollBar
                policy: ScrollBar.AsNeeded
                visible: lessonsListView.contentWidth > lessonsListView.width && lessonsListView.scrollBarVisible

                onPressedChanged: {
                    if (pressed) {
                        lessonsListView.pauseAutoScroll()
                        lessonsListView.updateScrollBarVisible(true)
                    } else {
                        userInteractionTimer.restart()
                    }
                }
                onActiveChanged: {
                    if (active) {
                        lessonsListView.updateScrollBarVisible(true)
                    }
                }
            }

            Connections {
                target: lessonsBackend
                function onScrollRequested(index) {
                    if (lessonsListView.autoScrollEnabled && lessonsListView.contentWidth > lessonsListView.width) {
                        lessonsListView.scrollToIndex(index)
                    }
                }
            }

            // 目标 contentX：左 20%，末尾贴右缘；未实例化返回 NaN
            function computeTargetX(index) {
                forceLayout()
                var maxX = contentWidth - width
                if (maxX <= 0) return -1
                var it = itemAtIndex(index)
                if (!it) return NaN
                var itemX = it.x
                var target = itemX - 0.2 * width
                if (target <= 0) return 0
                if (target >= maxX) return maxX
                return target
            }

            // 滚动到索引：左 20% 平滑动画，锁定目标防抖
            function scrollToIndex(index) {
                forceLayout()
                if (!autoScrollEnabled) return
                if (contentWidth <= width) {
                    if (contentX !== 0) contentX = 0
                    return
                }
                // 动画中同一目标不打断
                if (scrollAnimating && lastScrollIndex === index) return
                if (lastScrollIndex === index && lastTargetX >= 0) {
                    if (Math.abs(contentX - lastTargetX) < 2) return
                    scrollAnimation.to = lastTargetX
                    scrollAnimation.start()
                    return
                }
                var targetX = computeTargetX(index)
                if (isNaN(targetX)) {
                    lastScrollIndex = -1
                    lastTargetX = -1
                    return
                }
                if (targetX < 0) {
                    lastScrollIndex = index
                    return
                }
                lastScrollIndex = index
                lastTargetX = targetX
                if (Math.abs(contentX - targetX) < 2) return
                if (scrollAnimation.running) scrollAnimation.stop()
                scrollAnimating = true
                scrollAnimation.to = targetX
                scrollAnimation.start()
            }

            // 动画结束精确对齐，修正宽度变化偏差
            function finalizeScroll() {
                if (lastScrollIndex < 0) return
                var targetX = computeTargetX(lastScrollIndex)
                if (isNaN(targetX)) return
                if (targetX < 0) return
                if (Math.abs(contentX - targetX) > 1) {
                    contentX = targetX
                }
                lastTargetX = targetX
            }

            function scrollToCurrentLesson() {
                var targetId = lessonsBackend.currentLessonId || lessonsBackend.nextLessonId
                if (!targetId) return
                var items = lessonsBackend.displayItems
                for (var i = 0; i < items.length; i++) {
                    if (items[i].type === "lesson" && items[i].id === targetId) {
                        scrollToIndex(i)
                        break
                    }
                }
            }

            NumberAnimation {
                id: scrollAnimation
                target: lessonsListView
                property: "contentX"
                duration: 400
                easing.type: Easing.OutCubic
                onRunningChanged: {
                    if (!running) {
                        lessonsListView.scrollAnimating = false
                        lessonsListView.finalizeScroll()
                    }
                }
            }

            Connections {
                target: lessonsBackend
                function onCurrentLessonIdChanged() {
                    if (lessonsListView.autoScrollEnabled) lessonsListView.scrollToCurrentLesson()
                }
                function onNextLessonIdChanged() {
                    if (lessonsListView.autoScrollEnabled) lessonsListView.scrollToCurrentLesson()
                }
                function onLessonsUpdated() {
                    if (lessonsListView.autoScrollEnabled) lessonsListView.scrollToCurrentLesson()
                }
            }
        }

        Item {
            id: rightSpacer
            height: parent.height
            width: centerSpacerWidth()
        }

        Item { width: 8 * lessonsBackend.scaleFactor; height: parent.height; visible: root.showTopButtons }

        RoundButton {
            id: button1
            objectName: "topButton1"
            visible: root.showTopButtons && !root.isInteractivePanel
            enabled: !lessonsBackend.switching && !lessonsBackend.edgeHiding  // 切换/贴边隐藏动画期间禁用防误操作
            hoverEnabled: true  // 供 tooltip 使用
            implicitWidth: 30 * lessonsBackend.scaleFactor
            implicitHeight: 30 * lessonsBackend.scaleFactor
            icon.name: {
                if (lessonsBackend.mode === "whiteboard") return "ic_fluent_weather_moon_20_regular"
                if (lessonsBackend.mode === "blackboard") return "ic_fluent_weather_sunny_20_regular"
                return "ic_fluent_weather_sunny_20_regular"
            }
            icon.width: 18 * lessonsBackend.scaleFactor
            icon.height: 18 * lessonsBackend.scaleFactor
            anchors.verticalCenter: parent.verticalCenter
            onClicked: {
                if (lessonsBackend.mode === "normal") {
                    lessonsBackend.enterWhiteboard()
                } else if (lessonsBackend.mode === "whiteboard") {
                    lessonsBackend.enterBlackboard()
                } else if (lessonsBackend.mode === "blackboard") {
                    lessonsBackend.enterWhiteboard()
                }
            }
        }

        Item { width: 10 * lessonsBackend.scaleFactor; height: parent.height; visible: root.showTopButtons && !root.isInteractivePanel }

        RoundButton {
            id: button2
            objectName: "topButton2"
            visible: root.showTopButtons && !root.isInteractivePanel
            enabled: !lessonsBackend.switching && !lessonsBackend.edgeHiding
            hoverEnabled: true
            implicitWidth: 30 * lessonsBackend.scaleFactor
            implicitHeight: 30 * lessonsBackend.scaleFactor
            icon.name: {
                if (lessonsBackend.mode !== "normal") return "ic_fluent_arrow_exit_20_regular"
                return "ic_fluent_weather_moon_20_regular"
            }
            icon.width: 18 * lessonsBackend.scaleFactor
            icon.height: 18 * lessonsBackend.scaleFactor
            anchors.verticalCenter: parent.verticalCenter
            onClicked: {
                if (lessonsBackend.mode === "normal") {
                    lessonsBackend.enterBlackboard()
                } else {
                    lessonsBackend.exitSpecialMode()
                }
            }
        }

        // 手写板模式胶囊（仅平板）：外壳仿 RinUI RoundButton 主题色，前景用顶栏黑白保持清晰。
        Item {
            id: handboardButton
            objectName: "topHandboardButton"
            visible: root.showTopButtons && root.isInteractivePanel
            enabled: !lessonsBackend.switching && !lessonsBackend.edgeHiding
            anchors.verticalCenter: parent.verticalCenter

            // 与顶栏一致（深白浅黑），避免主题灰
            readonly property color fgColor: effectiveDarkTheme ? "#ffffff" : "#000000"
            readonly property string actionMode: settingsBackend.specialModeAction === "whiteboard" ? "whiteboard" : "blackboard"
            readonly property real padX: 10 * lessonsBackend.scaleFactor
            implicitHeight: 34 * lessonsBackend.scaleFactor
            implicitWidth: hbRow.implicitWidth + 2 * padX
            // 禁用 0.65、按下 0.7
            opacity: !enabled ? 0.65 : (hbArea.pressed ? 0.7 : 1)
            Behavior on opacity { NumberAnimation { duration: 120 } }

            Rectangle {
                id: handboardBg
                anchors.fill: parent
                radius: height / 2
                border.width: Theme.currentTheme.appearance.borderWidth
                border.color: Theme.currentTheme.colors.controlBorderColor
                color: !handboardButton.enabled
                    ? Theme.currentTheme.colors.controlColor
                    : (hbArea.pressed
                        ? Theme.currentTheme.colors.controlTertiaryColor
                        : (hbArea.containsMouse
                            ? Theme.currentTheme.colors.controlSecondaryColor
                            : Theme.currentTheme.colors.controlQuaternaryColor))
                Behavior on color { ColorAnimation { duration: Utils.appearanceSpeed; easing.type: Easing.OutQuart } }
            }

            Row {
                id: hbRow
                anchors.centerIn: parent
                spacing: 6 * lessonsBackend.scaleFactor
                Icon {
                    id: hbIcon
                    width: 18 * lessonsBackend.scaleFactor
                    height: 18 * lessonsBackend.scaleFactor
                    size: 18 * lessonsBackend.scaleFactor
                    icon: "ic_fluent_whiteboard_20_regular"
                    color: handboardButton.fgColor
                    anchors.verticalCenter: parent.verticalCenter
                }
                Text {
                    id: hbText
                    text: handboardButton.actionMode === "whiteboard" ? qsTr("白板模式") : qsTr("黑板模式")
                    font.pixelSize: 13 * lessonsBackend.scaleFactor
                    font.family: lessonsBackend.fontFamily
                    font.weight: Font.Normal  // 不随全局字重
                    color: handboardButton.fgColor
                    verticalAlignment: Text.AlignVCenter
                    anchors.verticalCenter: parent.verticalCenter
                }
            }

            MouseArea {
                id: hbArea
                anchors.fill: parent
                hoverEnabled: true
                onClicked: lessonsBackend.enterHandboardMode()
            }
        }

        // 尾部留白：平板与按钮上下间距一致，投影 13px
        Item {
            width: root.isInteractivePanel
                ? Math.max(0, (root.height - handboardButton.implicitHeight) / 2)
                : 13 * lessonsBackend.scaleFactor
            height: parent.height
        }
    }

    // 悬停渐隐拦截层：覆盖课程列表区，开启时吞掉鼠标事件；按钮带不在范围内。
    MouseArea {
        id: fadeBlock
        visible: root.hoverFadeActive
        enabled: root.hoverFadeActive
        z: 5
        x: (13 + 30 + 8) * lessonsBackend.scaleFactor
        y: 0
        width: availableListViewWidth()
        height: root.height
        hoverEnabled: true
        acceptedButtons: Qt.LeftButton | Qt.RightButton | Qt.MiddleButton
        cursorShape: Qt.ArrowCursor
        onPressed: (mouse) => { mouse.accepted = true }
        onReleased: (mouse) => { mouse.accepted = true }
        onClicked: (mouse) => { mouse.accepted = true }
        onDoubleClicked: (mouse) => { mouse.accepted = true }
        onWheel: (wheel) => { wheel.accepted = true }
    }

    // 按钮悬浮提示：居中于按钮、胶囊下方 5px；显示时临时移除 mask（引用计数）。提示用系统字体。
    Rectangle {
        id: tooltip0
        width: tip0Text.implicitWidth + 18
        height: 30
        radius: 6
        border.width: 1
        color: effectiveDarkTheme ? "#2c2c2c" : "#F9F9F9"
        border.color: effectiveDarkTheme ? Qt.rgba(1, 1, 1, 0.2) : Qt.rgba(0, 0, 0, 0.0578)
        x: switchButton.x + switchButton.width / 2 - width / 2
        y: root.height + 5
        z: 10
        opacity: switchButton.hovered ? 1 : 0
        visible: opacity > 0.01
        Behavior on opacity {
            NumberAnimation { duration: 150; easing.type: Easing.OutCubic }
        }
        property bool maskActive: false
        onVisibleChanged: {
            if (visible && !maskActive) {
                lessonsBackend.hideWidgetMask()
                maskActive = true
            } else if (!visible && maskActive) {
                fadeOutTimer0.start()
            }
        }
        Timer {
            id: fadeOutTimer0
            interval: 160
            onTriggered: {
                if (tooltip0.maskActive && !tooltip0.visible) {
                    lessonsBackend.showWidgetMask()
                    tooltip0.maskActive = false
                }
            }
        }
        Text {
            id: tip0Text
            anchors.centerIn: parent
            text: qsTr("换课")
            font.pixelSize: 12 * lessonsBackend.scaleFactor
            font.family: Qt.application.font.family
            color: effectiveDarkTheme ? "#ffffff" : "#000000"
        }
    }

    Rectangle {
        id: tooltip1
        width: tip1Text.implicitWidth + 18
        height: 30
        radius: 6
        border.width: 1
        color: effectiveDarkTheme ? "#2c2c2c" : "#F9F9F9"
        border.color: effectiveDarkTheme ? Qt.rgba(1, 1, 1, 0.2) : Qt.rgba(0, 0, 0, 0.0578)
        x: button1.x + button1.width / 2 - width / 2
        y: root.height + 5
        z: 10
        opacity: button1.hovered ? 1 : 0
        visible: opacity > 0.01
        Behavior on opacity {
            NumberAnimation { duration: 150; easing.type: Easing.OutCubic }
        }
        property bool maskActive: false
        onVisibleChanged: {
            if (visible && !maskActive) {
                lessonsBackend.hideWidgetMask()
                maskActive = true
            } else if (!visible && maskActive) {
                fadeOutTimer1.start()
            }
        }
        Timer {
            id: fadeOutTimer1
            interval: 160
            onTriggered: {
                if (tooltip1.maskActive && !tooltip1.visible) {
                    lessonsBackend.showWidgetMask()
                    tooltip1.maskActive = false
                }
            }
        }
        Text {
            id: tip1Text
            anchors.centerIn: parent
            text: lessonsBackend.mode === "whiteboard" ? qsTr("熄屏模式") : qsTr("白板模式")
            font.pixelSize: 12 * lessonsBackend.scaleFactor
            font.family: Qt.application.font.family
            color: effectiveDarkTheme ? "#ffffff" : "#000000"
        }
    }

    Rectangle {
        id: tooltip2
        width: tip2Text.implicitWidth + 18
        height: 30
        radius: 6
        border.width: 1
        color: effectiveDarkTheme ? "#2c2c2c" : "#F9F9F9"
        border.color: effectiveDarkTheme ? Qt.rgba(1, 1, 1, 0.2) : Qt.rgba(0, 0, 0, 0.0578)
        x: button2.x + button2.width / 2 - width / 2
        y: root.height + 5
        z: 10
        opacity: button2.hovered ? 1 : 0
        visible: opacity > 0.01
        Behavior on opacity {
            NumberAnimation { duration: 150; easing.type: Easing.OutCubic }
        }
        property bool maskActive: false
        onVisibleChanged: {
            if (visible && !maskActive) {
                lessonsBackend.hideWidgetMask()
                maskActive = true
            } else if (!visible && maskActive) {
                fadeOutTimer2.start()
            }
        }
        Timer {
            id: fadeOutTimer2
            interval: 160
            onTriggered: {
                if (tooltip2.maskActive && !tooltip2.visible) {
                    lessonsBackend.showWidgetMask()
                    tooltip2.maskActive = false
                }
            }
        }
        Text {
            id: tip2Text
            anchors.centerIn: parent
            text: lessonsBackend.mode === "normal" ? qsTr("熄屏模式") : qsTr("退出")
            font.pixelSize: 12 * lessonsBackend.scaleFactor
            font.family: Qt.application.font.family
            color: effectiveDarkTheme ? "#ffffff" : "#000000"
        }
    }

    // 列表可用宽：总宽减两侧固定元素（不用 contentWidth）；平板/投影右侧占用不同
    function availableListViewWidth() {
        var s = lessonsBackend.scaleFactor
        if (!root.showTopButtons) {
            return root.width - (13 + 13) * s
        }
        if (root.isInteractivePanel) {
            // 左 13+30+8；右 8+胶囊宽+尾部留白
            var tailPad = Math.max(0, (root.height - handboardButton.implicitHeight) / 2)
            return root.width - (13 + 30 + 8) * s - (8 * s + tailPad) - handboardButton.width
        }
        return root.width - (13 + 30 + 8 + 8 + 30 + 12 + 30 + 13) * s
    }

    // 居中 spacer：左右各占剩余一半，超宽返回 0
    function centerSpacerWidth() {
        var aw = availableListViewWidth()
        var cw = lessonsListView.contentWidth
        if (cw <= 0) {
            return 0
        }
        return Math.max(0, (aw - cw) / 2)
    }
}