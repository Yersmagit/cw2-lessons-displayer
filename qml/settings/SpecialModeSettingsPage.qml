import QtQuick 2.15
import QtQuick.Controls 2.15
import QtQuick.Layouts 1.15
import RinUI

// “特殊模式”设置页：倒计时样式、下课后自动关闭（自动保存）；ComboBox/SpinBox 用静态 ListModel。
ColumnLayout {
    id: root
    spacing: 4

    // 平板叫“手写板模式”，投影设备叫“熄屏/白板模式”
    readonly property bool isPanel: settingsBackend.deviceType === "interactive_panel"

    Text {
        typography: Typography.BodyStrong
        text: root.isPanel ? "手写板模式" : "熄屏/白板模式"
    }

    SettingCard {
        Layout.fillWidth: true
        icon.name: "ic_fluent_timer_20_regular"
        title: "倒计时样式"
        description: root.isPanel
            ? "手写板模式下高亮课程右侧倒计时的显示字号"
            : "熄屏/白板模式下高亮课程右侧倒计时的显示字号"

        ComboBox {
            // syncing 初始必须为 true，否则模型填充时会把 index 0 误写回
            property bool syncing: true
            model: ListModel {
                ListElement { text: "默认字号"; value: "default" }
                ListElement { text: "大字号"; value: "large" }
            }
            textRole: "text"

            onCurrentIndexChanged: {
                if (!syncing)
                    settingsBackend.setString("countdown_style", model.get(currentIndex).value)
            }

            Component.onCompleted: {
                for (var i = 0; i < model.count; i++) {
                    if (model.get(i).value === settingsBackend.getString("countdown_style")) {
                        currentIndex = i
                        break
                    }
                }
                syncing = false
            }
        }
    }

    // 笔触仿真（速度/压力→粗细）；投影设备无笔，非平板禁用（enabled 传播灰显）
    SettingExpander {
        Layout.fillWidth: true
        enabled: root.isPanel
        objectName: "penSimulationGroup"
        icon.name: "ic_fluent_ink_stroke_20_regular"
        title: "笔触仿真"
        description: "使笔触随书写速度、压力变化而具有洇墨效果"

        content: SettingsSwitch {
            settingKey: "pen_speed_pressure"
        }

        SettingItem {
            title: "洇墨程度"
            description: "笔触洇墨/粗细随书写速度变化的响应程度"

            ComboBox {
                property bool syncing: true
                model: ListModel {
                    ListElement { text: "柔和"; value: "soft" }
                    ListElement { text: "标准"; value: "standard" }
                    ListElement { text: "灵敏"; value: "sensitive" }
                }
                textRole: "text"

                onCurrentIndexChanged: {
                    if (!syncing)
                        settingsBackend.setString("pen_speed_sensitivity", model.get(currentIndex).value)
                }

                Component.onCompleted: {
                    for (var i = 0; i < model.count; i++) {
                        if (model.get(i).value === settingsBackend.getString("pen_speed_sensitivity")) {
                            currentIndex = i
                            break
                        }
                    }
                    syncing = false
                }
            }
        }
    }

    // 撤销栈步数上限（0=关闭）；下拉给常用档，也可直接输入 0~100；投影设备无手写板，整卡禁用
    SettingCard {
        Layout.fillWidth: true
        objectName: "undoStepsCard"
        enabled: root.isPanel
        opacity: root.isPanel ? 1.0 : 0.6
        Behavior on opacity { NumberAnimation { duration: 150; easing.type: Easing.OutQuad } }
        icon.name: "ic_fluent_arrow_undo_20_regular"
        title: "最大撤销步数"
        description: "手写板撤销功能存储的步数上限，减小有助于提高性能"

        ComboBox {
            objectName: "undoStepsBox"   // 供离屏测试按 objectName 取到
            // syncing 初始必须为 true，否则初始化会误写回
            property bool syncing: true

            editable: true
            model: ["50", "30", "10"]
            validator: IntValidator { bottom: 0; top: 100 }
            // 比 RinUI 默认宽度再宽 20px（可编辑态偏窄）
            implicitWidth: Math.max(contentItem.implicitWidth + 50, 60) + 20

            // 当前值同时写 editText 和 currentIndex：Qt 在失焦/下拉重开时会用
            // textAt(currentIndex) 覆盖文本，自定义值须令 currentIndex=-1。
            function showValue(v) {
                syncing = true
                currentIndex = model.indexOf(String(v))   // 先 index 后文本：置 -1 会清空文本
                editText = String(v)
                syncing = false
            }

            // 夹到 0~100 写设置；silent 时不规范化文本（输入 "007" 不应就地变 "7"）
            function applyValue(silent) {
                if (syncing)
                    return
                var txt = String(editText).trim()
                if (txt === "")
                    return
                var v = parseInt(txt, 10)
                if (isNaN(v))
                    return
                v = Math.max(0, Math.min(100, v))
                if (v !== settingsBackend.getInt("undo_max_steps"))
                    settingsBackend.setInt("undo_max_steps", v)
                if (!silent)
                    showValue(v)
            }

            // 明确确认（回车/下拉/失焦）：落库并规范化；空/非法输入恢复生效值
            function commit() {
                if (syncing)
                    return
                var txt = String(editText).trim()
                var v = parseInt(txt, 10)
                if (txt === "" || isNaN(v)) {
                    showValue(settingsBackend.getInt("undo_max_steps"))
                    return
                }
                applyValue(false)
            }

            // 输入即落库：Loader 卸载页时常不触发失焦，不能只靠 commit
            onEditTextChanged: if (!syncing) applyValue(true)
            // 回车/下拉后焦点交回页面根，否则光标一直留着
            onActivated: {
                commit()
                root.forceActiveFocus()
            }
            onAccepted: {
                commit()
                root.forceActiveFocus()
            }
            onActiveFocusChanged: if (!activeFocus) commit()
            Component.onDestruction: applyValue(true)

            Component.onCompleted: showValue(settingsBackend.getInt("undo_max_steps"))
        }
    }

    SettingExpander {
        Layout.fillWidth: true
        icon.name: "ic_fluent_power_20_regular"
        title: "下课后自动关闭"
        description: root.isPanel
            ? "在下课后的一定时间关闭手写板模式"
            : "在下课后的一定时间关闭熄屏/白板模式"

        content: SettingsSwitch {
            settingKey: "auto_close_after_class"
        }

        SettingItem {
            title: "延迟时间"
            description: root.isPanel
                ? "下课后关闭手写板模式的延迟时间"
                : "下课后关闭熄屏/白板模式的延迟时间"

            RowLayout {
                spacing: 8

                SpinBox {
                    id: delaySpin
                    property bool syncing: true
                    from: 0
                    to: 1000
                    stepSize: 1
                    editable: true

                    onValueChanged: {
                        if (!syncing)
                            settingsBackend.setInt("auto_close_delay", value)
                    }

                    // SpinBox.value 只在编辑完成时更新；文本变化即同步（输入即保存）
                    Connections {
                        target: delaySpin.contentItem
                        ignoreUnknownSignals: true
                        function onTextEdited() {
                            var t = String(delaySpin.contentItem.text).trim()
                            var v = parseInt(t, 10)
                            if (!isNaN(v) && v >= delaySpin.from && v <= delaySpin.to)
                                delaySpin.value = v
                        }
                        function onAccepted() { root.forceActiveFocus() }
                    }

                    Component.onCompleted: {
                        value = settingsBackend.getInt("auto_close_delay")
                        syncing = false
                    }
                }

                ComboBox {
                    property bool syncing: true
                    model: ListModel {
                        ListElement { text: "分"; value: "min" }
                        ListElement { text: "秒"; value: "sec" }
                    }
                    textRole: "text"

                    onCurrentIndexChanged: {
                        if (!syncing)
                            settingsBackend.setString("auto_close_unit", model.get(currentIndex).value)
                    }

                    Component.onCompleted: {
                        for (var i = 0; i < model.count; i++) {
                            if (model.get(i).value === settingsBackend.getString("auto_close_unit")) {
                                currentIndex = i
                                break
                            }
                        }
                        syncing = false
                    }
                }
            }
        }
    }
}
