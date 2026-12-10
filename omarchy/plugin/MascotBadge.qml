import QtQuick

// The "?" a look wears while Omi waits for a yes or no. Pops in, then nudges now and
// then so a waiting question is hard to miss. Canvas units.
Item {
  id: badge
  required property Item m
  readonly property real r: m.compact ? 21 : 13
  x: (m.compact ? 80 : 85) - r
  y: (m.compact ? 20 : 15) - r
  width: r * 2
  height: r * 2
  visible: m.phase === "confirming"
  transformOrigin: Item.Center
  scale: visible ? 1 : 0
  Behavior on scale { NumberAnimation { duration: m.animate ? 420 : 0; easing.type: Easing.OutBack; easing.overshoot: 2.2 } }

  Rectangle {
    anchors.fill: parent
    radius: width / 2
    color: badge.m.urgent
    border.width: badge.m.compact ? 5 : 3
    border.color: badge.m.solidBackground
  }
  Text {
    anchors.centerIn: parent
    anchors.verticalCenterOffset: badge.r * 0.04
    textFormat: Text.PlainText
    text: "?"
    color: badge.m.solidBackground
    font.pixelSize: badge.r * 1.25
    font.weight: Font.Black
  }

  SequentialAnimation on rotation {
    running: badge.visible && badge.m.animate
    loops: Animation.Infinite
    PauseAnimation { duration: 1100 }
    NumberAnimation { to: -14; duration: 110; easing.type: Easing.OutCubic }
    NumberAnimation { to: 10; duration: 150; easing.type: Easing.InOutSine }
    NumberAnimation { to: 0; duration: 140; easing.type: Easing.OutCubic }
  }
}
