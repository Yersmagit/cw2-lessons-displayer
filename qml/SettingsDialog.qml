import QtQuick 2.15
import QtQuick.Controls 2.15
import QtQuick.Layouts 1.15
import RinUI

// 设置对话框：RinUI Dialog + 左侧栏切页 + 底部关闭；打开/关闭时禁用/恢复窗口 mask。
Dialog {
    id: root
    objectName: "pluginSettingsDialog"  // Python 侧 findChild 用
    title: qsTr("LessonBoard 设置")
    modal: true
    width: 680
    height: 520
    standardButtons: Dialog.Close

    // 强调色跟随主程序：Utils 是每引擎单例，主程序改色不会传播到本窗口
    Binding {
        target: Utils
        property: "primaryColor"
        value: lessonsBackend.themeAccent
        when: lessonsBackend.themeAccent !== ""
    }

    // 特殊模式条目标题/图标随设备类型变化（平板→手写板）
    property var pages: [
        { "title": "基本",     "icon": "ic_fluent_settings_20_regular",    "source": "settings/BasicSettingsPage.qml" },
        { "title": "特殊模式", "specialMode": true, "icon": "ic_fluent_paint_brush_20_regular", "source": "settings/SpecialModeSettingsPage.qml" },
        { "title": "高级",     "icon": "ic_fluent_options_20_regular",     "source": "settings/AdvancedSettingsPage.qml" }
    ]
    property var aboutPage: { "title": "关于", "icon": "ic_fluent_info_20_regular", "source": "settings/AboutSettingsPage.qml" }
    property int currentIndex: 0

    function openDialog() {
        if (typeof lessonsBackend.settingsDialogOpened === "function")
            lessonsBackend.settingsDialogOpened()
        currentIndex = (lessonsBackend.mode === "normal") ? 0 : 1
        sidebarList.currentIndex = currentIndex  // 手动同步（不能依赖绑定）
        pageLoader.active = false
        lessonsBackend.hideWidgetMask()
        lessonsBackend.holdTopmost()
        root.open()
        pageDelayTimer.start()
    }

    // 模态 Dialog 首次 open 时布局未稳，SettingExpander 说明文字可能消失；等 80ms 再加载页面。
    Timer {
        id: pageDelayTimer
        interval: 80
        repeat: false
        onTriggered: {
            pageLoader.active = true
        }
    }

    onClosed: {
        lessonsBackend.showWidgetMask()
        lessonsBackend.releaseTopmost()
        if (typeof lessonsBackend.settingsDialogClosed === "function")
            lessonsBackend.settingsDialogClosed()
        currentIndex = 0
        sidebarList.currentIndex = 0
    }

    contentItem: Item {
        ColumnLayout {
            id: contentColumn
            anchors.fill: parent
            spacing: 12

            Text {
                Layout.fillWidth: true
                typography: Typography.Subtitle
                text: root.title
            }

            RowLayout {
                Layout.fillWidth: true
                Layout.fillHeight: true
                spacing: 16

                // 侧边栏 185px：上方页面列表 + 底部固定“关于”
                ColumnLayout {
                    Layout.preferredWidth: 185
                    Layout.maximumWidth: 185
                    Layout.fillHeight: true
                    spacing: 0

                    ListView {
                        id: sidebarList
                        objectName: "sidebarList"
                        clip: true
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        model: root.pages
                        // 不能绑定 currentIndex：delegate 点击会解除绑定
                        delegate: ListViewDelegate {
                            Layout.fillWidth: true
                            // 新版 RinUI ListViewDelegate 用 contentItem 自定义内容
                            contentItem: RowLayout {
                                spacing: 8
                                Icon {
                                    name: modelData.specialMode
                                        ? (settingsBackend.deviceType === "interactive_panel"
                                            ? "ic_fluent_whiteboard_20_regular"
                                            : "ic_fluent_desktop_20_regular")
                                        : modelData.icon
                                    size: 22
                                }
                                Text {
                                    wrapMode: Text.NoWrap
                                    text: modelData.specialMode
                                        ? (settingsBackend.deviceType === "interactive_panel"
                                            ? "手写板模式"
                                            : modelData.title)
                                        : modelData.title
                                    elide: Text.ElideRight
                                    Layout.fillWidth: true
                                    Layout.rightMargin: 12
                                }
                            }
                            onClicked: {
                                root.currentIndex = index
                                sidebarList.currentIndex = index
                            }
                        }
                    }

                    Item {
                        id: aboutItem
                        objectName: "aboutItem"
                        Layout.fillWidth: true
                        Layout.preferredHeight: contents.implicitHeight + 20

                        property bool highlighted: root.currentIndex === root.pages.length
                        property bool hovered: aboutMouse.containsMouse

                        Rectangle {
                            anchors.fill: parent
                            anchors.leftMargin: 5
                            anchors.rightMargin: 5
                            anchors.topMargin: 3
                            radius: Theme.currentTheme.appearance.buttonRadius
                            color: aboutMouse.pressed
                                ? Theme.currentTheme.colors.subtleTertiaryColor
                                : (aboutItem.highlighted || aboutItem.hovered)
                                    ? Theme.currentTheme.colors.subtleSecondaryColor
                                    : Theme.currentTheme.colors.subtleColor

                            Behavior on color { ColorAnimation { duration: Utils.appearanceSpeed; easing.type: Easing.InOutQuart } }
                        }

                        Rectangle {
                            id: aboutIndicator
                            width: 3
                            height: contents.implicitHeight + 20 - 23
                            radius: 10
                            color: Theme.currentTheme.colors.primaryColor
                            anchors.left: parent.left
                            anchors.leftMargin: 5
                            anchors.verticalCenter: parent.verticalCenter
                            opacity: aboutItem.highlighted ? 1.0 : 0.0
                            Behavior on opacity { NumberAnimation { duration: Utils.animationSpeed; easing.type: Easing.OutQuad } }
                        }

                        RowLayout {
                            id: contents
                            anchors.fill: parent
                            anchors.leftMargin: 5 + 11
                            anchors.rightMargin: 5
                            anchors.topMargin: 3
                            spacing: 8

                            Icon {
                                icon: root.aboutPage.icon
                                size: 22
                            }
                            Text {
                                wrapMode: Text.NoWrap
                                text: root.aboutPage.title
                                elide: Text.ElideRight
                                Layout.fillWidth: true
                                Layout.rightMargin: 12
                            }
                        }

                        MouseArea {
                            id: aboutMouse
                            anchors.fill: parent
                            hoverEnabled: true
                            onClicked: {
                                root.currentIndex = root.pages.length
                                sidebarList.currentIndex = -1
                            }
                        }
                    }
                }

                ColumnLayout {
                    Layout.fillWidth: true
                    Layout.fillHeight: true

                    Flickable {
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        contentHeight: pageWrap.height
                        clip: true
                        ScrollBar.vertical: ScrollBar {}

                        Item {
                            id: pageWrap
                            width: parent ? parent.width : 0
                            height: pageLoader.height

                            Loader {
                                id: pageLoader
                                objectName: "pageLoader"
                                width: parent.width
                                source: root.currentIndex >= root.pages.length
                                    ? root.aboutPage.source
                                    : root.pages[root.currentIndex].source
                            }
                        }
                    }
                }
            }
        }

        // 点空白失焦保存层：accepted=false 不消费事件；须铺满内容区并外扩 30px（覆盖 Dialog 内边距）。
        MouseArea {
            objectName: "blankFocusCatcher"
            anchors.fill: parent
            anchors.margins: -30
            onPressed: {
                mouse.accepted = false
                if (pageLoader.item) pageLoader.item.forceActiveFocus()
            }
        }
    }
}
