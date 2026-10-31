import QtQuick 2.15
import QtQuick.Controls 2.15
import QtQuick.Layouts 1.15
import RinUI

// "特殊模式"设置页：倒计时样式、下课后自动关闭（自动保存）。根为 ColumnLayout，由 SettingsDialog 的 Flickable 承载滚动。
// ComboBox/SpinBox 写法与主程序完全一致（静态 ListModel；onCurrentIndexChanged/onValueChanged + if(focus)）。
ColumnLayout {
    id: root
    spacing: 4

    // 交互智能平板语境叫"手写板模式"，投影设备保持"熄屏/白板模式"（随设备类型设置自动刷新）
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
            // syncing 区分"程序化同步"与"用户变更"；⚠️ 必须初始为 true，否则模型填充时会把 index 0 误写回（覆盖已保存设置）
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

    // 笔触仿真：使笔触随书写速度、压力变化而具有洇墨效果（速度→粗细）。
    // header 右侧开关控制是否启用；展开项内选择"洇墨程度"（响应灵敏度）。
    // 仅交互智能平板有笔书写；投影设备无笔 → 非平板禁用（Qt/RinUI enabled 传播灰显）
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

    // 最大撤销步数：手写板撤销栈（内存 + 落盘 ops 表）的步数上限。
    // 可编辑 ComboBox：下拉给 50/30/10 三档常用值，也可直接输入 0~100 的整数（0 = 关闭撤销）。
    SettingCard {
        Layout.fillWidth: true
        icon.name: "ic_fluent_arrow_undo_20_regular"
        title: "最大撤销步数"
        description: "手写板撤销功能存储的步数上限，减小有助于提高性能"

        ComboBox {
            objectName: "undoStepsBox"   // 供离屏测试按 objectName 取到
            // syncing 区分"程序化同步"与"用户变更"；⚠️ 初始必须为 true，
            // 否则初始化写 editText 时会把空值/默认值误写回设置
            property bool syncing: true

            editable: true
            model: ["50", "30", "10"]
            validator: IntValidator { bottom: 0; top: 100 }
            // 比 RinUI 默认宽度再宽 20px（可编辑态默认偏窄，"100" 这类三位数挤得慌）
            implicitWidth: Math.max(contentItem.implicitWidth + 50, 60) + 20

            // 把"当前生效值"同时写进 editText **和** currentIndex。
            // ⚠️ 必须两者一致：Qt 在失焦/页面销毁/下拉重开时会把 editText 同步回
            // textAt(currentIndex)；若 currentIndex 留在默认的 0，就会把显示（进而把设置）
            // 悄悄冲成第一项 "50"（切到别的设置页再切回来就变 50 的根因）。
            // 非三档的自定义值 → currentIndex = -1（此时 Qt 不会用某一项文本覆盖输入）。
            function showValue(v) {
                syncing = true
                currentIndex = model.indexOf(String(v))   // 先定 index…
                editText = String(v)                      // …再写文本（置 -1 会清空文本）
                syncing = false
            }

            // 确认输入：夹到 0~100、写设置；silent=true 时不改写文本框
            // （打字过程中不要"顺手规范化"，否则输入 "007" 会被就地缩成 "7"，
            //  只有回车/选下拉/失焦这类"明确确认"才把文本规范化回写）
            function applyValue(silent) {
                if (syncing)
                    return
                var txt = String(editText).trim()
                if (txt === "")
                    return                       // 清空：不写设置（交给 commit 决定是否恢复显示）
                var v = parseInt(txt, 10)
                if (isNaN(v))
                    return                       // 非法输入：不写坏设置
                v = Math.max(0, Math.min(100, v))
                if (v !== settingsBackend.getInt("undo_max_steps"))
                    settingsBackend.setInt("undo_max_steps", v)
                if (!silent)
                    showValue(v)
            }

            // 明确确认（回车 / 选下拉 / 失焦）：落库 + 规范化显示；空/非法输入恢复生效值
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

            // 输入即落库（silent：不改写文本）：用户打完字就写进设置，
            // 切到别的设置页 / 关对话框都不会白打一行字。
            // 之前只靠失焦 commit，而 Loader 卸载页面时 onActiveFocusChanged 常常不触发
            // → "输入一个数，切页回来就没了"。
            onEditTextChanged: if (!syncing) applyValue(true)
            // 回车/选下拉：落库后把焦点交回页面根（否则光标一直留在这格，
            // 用户下一步点别处/切页前都不会“确认”）。
            onActivated: {
                commit()
                root.forceActiveFocus()
            }
            onAccepted: {
                commit()
                root.forceActiveFocus()
            }
            onActiveFocusChanged: if (!activeFocus) commit()   // 失焦也当作确认
            // 页面被卸载（切到其它设置页）前再兜一次：此时控件还活着，editText 仍可读
            Component.onDestruction: applyValue(true)

            Component.onCompleted: showValue(settingsBackend.getInt("undo_max_steps"))
        }
    }

    // 下课后自动关闭：header 右侧放开关，展开项内提供延迟时间（整数 + 单位）
    SettingExpander {
        Layout.fillWidth: true
        icon.name: "ic_fluent_power_20_regular"
        title: "下课后自动关闭"
        description: root.isPanel
            ? "在下课后的一定时间关闭手写板模式"
            : "在下课后的一定时间关闭熄屏/白板模式"

        // header 右侧开关
        content: SettingsSwitch {
            settingKey: "auto_close_after_class"
        }

        // 展开项：延迟时间（SpinBox 可输入 + 单位 ComboBox）
        SettingItem {
            title: "延迟时间"
            description: root.isPanel
                ? "下课后关闭手写板模式的延迟时间"
                : "下课后关闭熄屏/白板模式的延迟时间"

            RowLayout {
                spacing: 8

                SpinBox {
                    id: delaySpin
                    // 同 ComboBox：syncing 初始为 true，避免初始化期 value 赋值被误写回
                    property bool syncing: true
                    from: 0
                    to: 1000
                    stepSize: 1
                    editable: true

                    // 值变化即保存（箭头/滚轮/editable 输入提交后）
                    onValueChanged: {
                        if (!syncing)
                            settingsBackend.setInt("auto_close_delay", value)
                    }

                    // SpinBox 的 value 只在 editingFinished（回车/失焦）时更新 —— 若焦点一直
                    // 留在框里，输入的数就丢了。这里在文本变化时就把合法值同步进 value，
                    // 输入即落库（与「最大撤销步数」同一个道理）。
                    Connections {
                        target: delaySpin.contentItem
                        ignoreUnknownSignals: true
                        function onTextEdited() {
                            var t = String(delaySpin.contentItem.text).trim()
                            var v = parseInt(t, 10)
                            if (!isNaN(v) && v >= delaySpin.from && v <= delaySpin.to)
                                delaySpin.value = v
                        }
                        // 回车：确认后把焦点交回页面根（"输入完按回车就该结束编辑"）
                        function onAccepted() { root.forceActiveFocus() }
                    }

                    Component.onCompleted: {
                        value = settingsBackend.getInt("auto_close_delay")
                        syncing = false
                    }
                }

                ComboBox {
                    // 同倒计时样式 ComboBox：syncing 初始为 true，防止初始化误写回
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
