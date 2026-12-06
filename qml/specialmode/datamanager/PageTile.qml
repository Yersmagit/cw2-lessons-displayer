import QtQuick 2.15

// 文件管理页单个页面条目（对齐设计稿）：格子 152×122、缩略图 128×80 内缩 12。
// 当前页 2px 描边+底色+标题加粗；Loader 按需加载，cache:false 关闭后不留图片缓存。
Item {
    id: root

    property string title: ""
    property string source: ""
    property bool current: false
    property int thumbW: 128
    property int thumbH: 80
    property int pad: 12
    property int tileRadius: 8
    property int thumbRadius: 8
    property int fadeMs: 250
    // 面板按 mtime 排行算出的启动延迟（ms），到点才真正加载
    property int loadDelay: 0
    property bool loadReady: loadDelay <= 0
    // 标题块高 30（= 设计稿 122 - 12 - 80）
    readonly property int titleGap: 6
    readonly property int titleH: 18
    readonly property int titleBlockH: 30

    readonly property bool lightMode: lessonsBackend.mode === "whiteboard"
    readonly property color fg: lightMode ? "#000000" : "#FFFFFF"
    readonly property color pickColor: lightMode ? "#1A000000" : "#26F2F2F2"
    readonly property color hoverColor: lightMode ? "#0D000000" : "#1AFFFFFF"
    readonly property color thumbFill: lightMode ? "#26A6A6A6" : "#26000000"
    readonly property color thumbStroke: lightMode ? "#26121212" : "#26F2F2F2"
    readonly property int frameBorderWidth: root.current ? 2 : 1
    readonly property color frameBorderColor: root.current ? root.fg : root.thumbStroke

    signal activated()

    implicitWidth: 152
    implicitHeight: root.pad + root.thumbH + root.titleBlockH

    Rectangle {
        anchors.fill: parent
        radius: root.tileRadius
        color: root.current ? root.pickColor
                            : (ma.containsMouse ? root.hoverColor : "transparent")
        Behavior on color { ColorAnimation { duration: 120 } }
    }

    Rectangle {
        id: frame
        x: root.pad
        y: root.pad
        width: root.thumbW
        height: root.thumbH
        radius: root.thumbRadius
        color: root.thumbFill
        border.width: root.frameBorderWidth
        border.color: root.frameBorderColor
        Behavior on border.color { ColorAnimation { duration: 120 } }

        Image {
            objectName: "dataManagerThumb"
            anchors.fill: parent
            anchors.margins: 2
            source: root.loadReady ? root.source : ""
            fillMode: Image.PreserveAspectFit
            asynchronous: true
            cache: false          // 关闭面板即释放

            // 只渐显一次，换 URL 重载时保持不透明、不再闪
            property bool fadedIn: false
            opacity: fadedIn ? 1 : 0
            Behavior on opacity { NumberAnimation { duration: root.fadeMs; easing.type: Easing.OutCubic } }

            function checkFaded() {
                if (status === Image.Ready)
                    fadedIn = true
            }
            onStatusChanged: checkFaded()
            Component.onCompleted: checkFaded()
        }
    }

    Timer {
        interval: root.loadDelay
        running: root.loadDelay > 0 && !root.loadReady
        onTriggered: root.loadReady = true
    }

    Text {
        id: titleText
        objectName: "dataManagerTileTitle"
        x: 0
        y: root.pad + root.thumbH + root.titleGap
        width: root.width
        height: root.titleH
        text: root.title
        color: root.fg
        font.family: Qt.application.font.family
        font.pixelSize: 13
        font.bold: root.current
        horizontalAlignment: Text.AlignHCenter
        verticalAlignment: Text.AlignVCenter
        elide: Text.ElideRight
        wrapMode: Text.NoWrap
    }

    MouseArea {
        id: ma
        anchors.fill: parent
        hoverEnabled: true
        cursorShape: Qt.PointingHandCursor
        onClicked: root.activated()
    }
}
