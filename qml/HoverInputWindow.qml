import QtQuick 2.15
import QtQuick.Window 2.15

// 悬停渐隐的透明输入层：mask 只留按钮带，点击坐标交 Python 解析。
Window {
    id: root
    visible: false
    color: "transparent"
    flags: Qt.FramelessWindowHint | Qt.Tool | Qt.WindowStaysOnTopHint

    MouseArea {
        id: hitArea
        anchors.fill: parent
        acceptedButtons: Qt.LeftButton | Qt.RightButton
        hoverEnabled: true
        onClicked: (mouse) => {
            if (typeof hoverInputBackend === "undefined")
                return
            hoverInputBackend.hoverInputClicked(mouse.x, mouse.y, mouse.button)
        }
    }
}
