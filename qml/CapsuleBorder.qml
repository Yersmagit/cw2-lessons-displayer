import QtQuick 2.15
import Qt5Compat.GraphicalEffects

// 胶囊双描边：照搬主程序默认主题 Widget.qml——外 1px 灰渐变 + 内 1px 对角亮渐变。
Item {
    id: root

    property real radius: 0
    property real borderWidth: 1
    // 主程序 borderColor：浅色主题纯白、深色主题白 40%
    property color accentColor: "#ffffff"
    // 内描边 ×1.2、上限 1
    property real opacityFactor: 1

    Item {
        objectName: "capsuleOuterBorder"
        anchors.fill: parent
        opacity: root.opacityFactor
        Behavior on opacity {
            NumberAnimation { duration: 400; easing.type: Easing.OutCubic }
        }

        Rectangle {
            id: outerBorderSource
            objectName: "capsuleOuterBorderSource"
            anchors.fill: parent
            radius: root.radius
            layer.enabled: true
            layer.effect: LinearGradient {
                start: Qt.point(0, 0)
                end: Qt.point(0, height)
                gradient: Gradient {
                    GradientStop { position: 0.00; color: Qt.rgba(0x8d/255, 0x8d/255, 0x8d/255, 0.75) }
                    GradientStop { position: 1.00; color: Qt.rgba(0x27/255, 0x27/255, 0x27/255, 0.40) }
                }
            }
        }

        layer.enabled: true
        layer.effect: OpacityMask {
            maskSource: Rectangle {
                width: outerBorderSource.width
                height: outerBorderSource.height
                radius: outerBorderSource.radius
                color: "transparent"
                border.width: root.borderWidth
            }
        }
    }

    Item {
        objectName: "capsuleInnerBorder"
        anchors.fill: parent
        anchors.margins: root.borderWidth
        opacity: Math.min(1, root.opacityFactor * 1.2)
        Behavior on opacity {
            NumberAnimation { duration: 400; easing.type: Easing.OutCubic }
        }

        Rectangle {
            id: innerBorderSource
            objectName: "capsuleInnerBorderSource"
            anchors.fill: parent
            radius: Math.max(root.radius - root.borderWidth, 0)
            layer.enabled: true
            layer.effect: LinearGradient {
                start: Qt.point(0, 0)
                end: Qt.point(width, height)
                gradient: Gradient {
                    GradientStop { position: 0; color: root.accentColor }
                    GradientStop { position: 0.5; color: Qt.rgba(1, 1, 1, 0) }
                    GradientStop { position: 0.6; color: Qt.rgba(1, 1, 1, 0) }
                    GradientStop { position: 1; color: root.accentColor }
                }
            }
        }

        layer.enabled: true
        layer.effect: OpacityMask {
            maskSource: Rectangle {
                width: innerBorderSource.width
                height: innerBorderSource.height
                radius: innerBorderSource.radius
                color: "transparent"
                border.width: root.borderWidth
            }
        }
    }
}
