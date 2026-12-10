import QtQuick

// Little z's drifting up while Omi sleeps (offline). Hidden at bar size. Canvas units.
Item {
  id: zzz
  required property Item m
  property real originX: 78
  property real originY: 22
  property real t: 0.3
  visible: m.phase === "offline" && !m.compact

  NumberAnimation on t {
    running: zzz.visible && zzz.m.animate
    from: 0; to: 1
    duration: 3000
    loops: Animation.Infinite
  }

  Repeater {
    model: 2
    Text {
      required property int index
      readonly property real p: (zzz.t + index * 0.5) % 1
      textFormat: Text.PlainText
      text: "z"
      color: zzz.m.foreground
      font.pixelSize: index === 0 ? 15 : 11
      font.weight: Font.Bold
      x: zzz.originX + index * 7 + p * 6
      y: zzz.originY - 16 - p * 14
      opacity: Math.sin(p * Math.PI) * 0.75
    }
  }
}
