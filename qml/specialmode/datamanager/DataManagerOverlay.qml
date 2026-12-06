import QtQuick 2.15
import "."

// 数据管理弹层：全屏半透明黑蒙层 + 居中数据管理页。
// 只在打开时由 Loader 加载，关闭置空即销毁缩略图；点关闭按钮或蒙层都关闭。
Item {
    id: root
    objectName: "dataManagerOverlay"

    signal closeRequested()
    signal pageRequested(int index)
    signal historyRequested(string file)

    Rectangle {
        objectName: "dataManagerMask"
        anchors.fill: parent
        color: "#8C000000"
    }
    MouseArea {
        objectName: "dataManagerMaskArea"
        anchors.fill: parent
        onClicked: root.closeRequested()
    }

    DataManagerPanel {
        id: panel
        objectName: "dataManagerPanel"
        anchors.centerIn: parent
        onCloseRequested: root.closeRequested()
        onPageActivated: (index) => {
            root.pageRequested(index)
            root.closeRequested()
        }
        onHistoryActivated: (file) => {
            root.historyRequested(file)
            root.closeRequested()
        }
    }
}
