import QtQuick 2.15
import QtQuick.Controls 2.15
import QtQuick.Layouts 1.15
import RinUI

// “基本”设置页：设备类型、小组件层级等（自动保存）；ComboBox 用静态 ListModel，不要动态 append。
ColumnLayout {
    id: root
    spacing: 4

    // 平板才有“手写板模式”胶囊按钮；投影设备是白板/熄屏双按钮
    readonly property bool isPanel: settingsBackend.deviceType === "interactive_panel"

    Text {
        typography: Typography.BodyStrong
        text: "基本"
    }

    SettingExpander {
        Layout.fillWidth: true
        icon.name: "ic_fluent_tablet_20_regular"
        title: "设备类型"
        description: "选择“交互智能平板”后将提供笔书写功能"
        expanded: true

        SettingItem {
            // syncing 初始 true 防误写回；RadioButton 在 rightContent，须用 id 引用
            id: deviceItem
            property bool syncing: true

            ButtonGroup { id: deviceGroup }

            RadioButton {
                id: interactiveRadio
                text: "交互智能平板"
                ButtonGroup.group: deviceGroup
                onCheckedChanged: {
                    if (!deviceItem.syncing && checked)
                        settingsBackend.setString("device_type", "interactive_panel")
                }
            }
            RadioButton {
                id: projectorRadio
                text: "投影设备或其他"
                ButtonGroup.group: deviceGroup
                onCheckedChanged: {
                    if (!deviceItem.syncing && checked)
                        settingsBackend.setString("device_type", "projector")
                }
            }

            Component.onCompleted: {
                if (settingsBackend.getString("device_type") === "interactive_panel")
                    interactiveRadio.checked = true
                else
                    projectorRadio.checked = true
                deviceItem.syncing = false
            }
        }
    }

    // 额外 4px（ColumnLayout spacing 4）
    Text {
        typography: Typography.BodyStrong
        text: "小组件"
        Layout.topMargin: 4
    }

    SettingCard {
        Layout.fillWidth: true
        icon.name: "ic_fluent_layer_20_regular"
        title: "小组件层级"
        description: "控制本插件小组件的窗口层级"

        ComboBox {
            property bool syncing: true
            model: ListModel {
                ListElement { text: "跟随软件设置"; value: "follow" }
                ListElement { text: "始终置顶"; value: "top" }
                ListElement { text: "始终置底"; value: "bottom" }
            }
            textRole: "text"

            onCurrentIndexChanged: {
                if (!syncing)
                    settingsBackend.setString("widgets_layer", model.get(currentIndex).value)
            }

            Component.onCompleted: {
                for (var i = 0; i < model.count; i++) {
                    if (model.get(i).value === settingsBackend.getString("widgets_layer")) {
                        currentIndex = i
                        break
                    }
                }
                syncing = false
            }
        }
    }

    // 手写板模式（仅平板）；投影设备右侧是双按钮，故整卡禁用并淡化
    SettingCard {
        Layout.fillWidth: true
        enabled: root.isPanel
        opacity: root.isPanel ? 1.0 : 0.6
        Behavior on opacity { NumberAnimation { duration: 150; easing.type: Easing.OutQuad } }
        objectName: "specialModeCard"
        icon.name: "ic_fluent_whiteboard_20_regular"
        title: "手写板模式"
        description: "单击课程列表右侧按钮后打开的模式"

        ComboBox {
            property bool syncing: true
            model: ListModel {
                ListElement { text: "黑板模式"; value: "blackboard" }
                ListElement { text: "白板模式"; value: "whiteboard" }
            }
            textRole: "text"

            onCurrentIndexChanged: {
                if (!syncing)
                    settingsBackend.setString("special_mode_action", model.get(currentIndex).value)
            }

            Component.onCompleted: {
                for (var i = 0; i < model.count; i++) {
                    if (model.get(i).value === settingsBackend.getString("special_mode_action")) {
                        currentIndex = i
                        break
                    }
                }
                syncing = false
            }
        }
    }

    SettingCard {
        Layout.fillWidth: true
        icon.name: "ic_fluent_eye_off_20_regular"
        title: "迷你模式时隐藏"
        description: "在小组件进入迷你模式时不显示灵动条小组件"

        SettingsSwitch {
            settingKey: "hide_in_mini_mode"
        }
    }
}
