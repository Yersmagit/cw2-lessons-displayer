import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import RinUI
import ClassWidgets.Plugins

// 主程序设置页的“插件设置”入口：布局照搬 Introduction 组件（Frame + 左图右文 + 右下按钮）。
PluginPage {
    id: root
    pluginId: "com.yersmagit.lessonsdisplayer"
    title: qsTr("LessonBoard")

    ColumnLayout {
        Layout.fillWidth: true
        spacing: 12

        Frame {
            Layout.fillWidth: true
            padding: 24

            RowLayout {
                anchors.fill: parent
                spacing: 24

                Image {
                    Layout.alignment: Qt.AlignCenter
                    Layout.preferredWidth: 120
                    Layout.preferredHeight: 104
                    Layout.maximumWidth: 120
                    Layout.maximumHeight: 104
                    fillMode: Image.PreserveAspectFit
                    source: Qt.resolvedUrl("../icon.png")
                }

                ColumnLayout {
                    Layout.fillWidth: true
                    Layout.alignment: Qt.AlignHCenter
                    spacing: 12

                    Text {
                        Layout.fillWidth: true
                        typography: Typography.BodyLarge
                        text: qsTr("LessonBoard 课程灵动条 & 手写板")
                    }
                    Text {
                        Layout.fillWidth: true
                        text: qsTr("管理本插件小组件的显示与层级，以及手写板模式等选项。\n插件设置也可以在小组件右键菜单中选择“设置”打开。")
                    }
                    Button {
                        flat: true
                        highlighted: true
                        Layout.alignment: Qt.AlignRight
                        icon.name: "ic_fluent_arrow_right_20_regular"
                        text: qsTr("LessonBoard 设置")
                        onClicked: {
                            if (backend && typeof backend.openSettingsDialog === "function")
                                backend.openSettingsDialog()
                        }
                    }
                }
            }
        }
    }
}
