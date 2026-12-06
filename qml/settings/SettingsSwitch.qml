import QtQuick 2.15
import QtQuick.Controls 2.15
import QtQuick.Layouts 1.15
import RinUI

// 设置项 Switch：自动加载/保存并随 settingsChanged 刷新；syncing 防止程序化同步误写回。
Switch {
    id: root

    property string settingKey: ""

    property bool syncing: false

    Layout.alignment: Qt.AlignVCenter

    Component.onCompleted: root.syncFromBackend()

    onToggled: {
        if (!root.syncing)
            settingsBackend.setBool(root.settingKey, root.checked)
    }

    function syncFromBackend() {
        root.syncing = true
        root.checked = settingsBackend.getBool(root.settingKey)
        root.syncing = false
    }

    Connections {
        target: settingsBackend
        function onSettingsChanged() {
            root.syncFromBackend()
        }
    }
}
