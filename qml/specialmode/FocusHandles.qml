import QtQuick 2.15
import RinUI

// 两阶段图形第二阶段的探针手柄层（z55）：位置来自后端 focusProbeHandles，可拖拽。
// 用固定实例而非 Repeater：模型每帧变新数组会重建 delegate，拖拽中 MouseArea 被销毁致松手不提交。
Item {
    id: root
    objectName: "focusHandles"

    readonly property var handles: whiteboardBackend.focusProbeHandles
    readonly property int count: (handles !== undefined && handles !== null) ? handles.length : 0
    readonly property bool active: whiteboardBackend.focusProbeActive === true && count >= 1
    readonly property string handleIcon: whiteboardBackend.focusHandleIcon
    readonly property real visR: 12
    readonly property real hitR: 16
    // 拖拽中只隐藏"圆 + 图标"两个视觉子项；隐藏整个 Item/MouseArea 会丢 grab，收不到松手事件。
    property bool dragging: false
    // 画布任意位置拖动探针时本地 dragging 为 false，需与后端标志取或。
    readonly property bool probeDragging: whiteboardBackend.focusProbeDragging === true
    readonly property bool hideVisual: dragging || probeDragging
    readonly property real px0: (active && count >= 1) ? handles[0][0] : 0
    readonly property real py0: (active && count >= 1) ? handles[0][1] : 0
    readonly property real px1: (active && count >= 2) ? handles[1][0] : 0
    readonly property real py1: (active && count >= 2) ? handles[1][1] : 0

    visible: active
    enabled: active
    // 第二阶段可能被别处结束（如拖拽中在画布按下），复位本地拖拽标志。
    onActiveChanged: if (!active) dragging = false

    component FocusHandle: Item {
        id: handle
        property int idx: 0
        property real px: 0
        property real py: 0
        property bool showVisual: !root.hideVisual
        objectName: "focusHandle_" + handle.idx
        width: root.hitR * 2
        height: root.hitR * 2
        x: handle.px - root.hitR
        y: handle.py - root.hitR

        Rectangle {
            objectName: "focusHandleVis"
            visible: handle.showVisual
            anchors.centerIn: parent
            width: root.visR * 2
            height: root.visR * 2
            radius: root.visR
            color: "white"
            border.width: 1
            border.color: "black"
        }
        // 图标 18px + 下移 1px 才与圆心对齐（漏掉会高 1px）。
        Icon {
            objectName: "focusHandleIcon"
            visible: handle.showVisual
            anchors.centerIn: parent
            anchors.verticalCenterOffset: 1
            name: root.handleIcon
            size: 18
            color: "black"
        }
        MouseArea {
            anchors.fill: parent
            cursorShape: Qt.SizeAllCursor
            // mapToItem 返回 point，不能对 point 用展开语法（会 TypeError）。
            onPressed: (m) => {
                root.dragging = true
                var p = mapToItem(root, m.x, m.y)
                whiteboardBackend.beginFocusProbe(handle.idx, p.x, p.y)
            }
            onPositionChanged: (m) => {
                var p = mapToItem(root, m.x, m.y)
                whiteboardBackend.dragFocusProbe(p.x, p.y)
            }
            onReleased: {
                root.dragging = false
                whiteboardBackend.endFocusProbe()
            }
            onCanceled: {
                root.dragging = false
                whiteboardBackend.endFocusProbe()
            }
        }
    }

    FocusHandle { idx: 0; px: root.px0; py: root.py0 }
    FocusHandle { idx: 1; px: root.px1; py: root.py1; visible: root.count >= 2 }
}
