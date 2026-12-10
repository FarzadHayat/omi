import QtQuick
import QtQuick.Shapes

// The original Omi: a glass squircle (the Omarchy "O") with a lit rim, a deep visor
// with a glare, glowing eyes and voice bars when it talks.
MascotCanvas {
  id: look
  readonly property color body: m.bodyColor
  readonly property real rim: m.compact ? 16 : 11

  MascotSoft {
    visible: !look.m.compact
    cx: 50; cy: 54; rx: 48; ry: 44
    color: look.body
    strength: 0.3 + look.m.breath * 0.06
  }

  // Breathing ring around the floating companion while it listens, acts or talks.
  Rectangle {
    id: halo
    visible: look.m.showHalo && (look.m.phase === "listening" || look.m.phase === "acting" || look.m.phase === "speaking")
    x: -12; y: -12; width: 124; height: 124
    radius: 42
    color: "transparent"
    border.width: 4
    border.color: look.m.phase === "speaking" ? look.m.foreground : look.m.accent
    opacity: 0.32
    SequentialAnimation on scale {
      running: halo.visible && look.m.animate
      loops: Animation.Infinite
      NumberAnimation { from: 0.96; to: 1.07; duration: 720; easing.type: Easing.InOutSine }
      NumberAnimation { from: 1.07; to: 0.96; duration: 720; easing.type: Easing.InOutSine }
    }
  }

  Item {
    width: 100; height: 100
    y: -look.m.bodyLift
    rotation: look.m.phase === "thinking" ? 9 * look.m.thinkGlanceX : 0
    scale: look.m.phase === "idle" ? 1 + 0.035 * look.m.breath : 1

    Rectangle {
      x: 6; y: 8; width: 88; height: 84
      radius: 31
      antialiasing: true
      gradient: Gradient {
        GradientStop { position: 0; color: look.m.lighter(look.body, 0.32) }
        GradientStop { position: 1; color: look.body }
      }
    }
    Rectangle {
      visible: !look.m.compact
      x: 7.2; y: 9.2; width: 85.6; height: 81.6
      radius: 29.8
      color: "transparent"
      border.width: 1.2
      border.color: Qt.rgba(1, 1, 1, 0.42)
    }
    Rectangle {
      x: 6 + look.rim; y: 8 + look.rim
      width: 88 - 2 * look.rim; height: 84 - 2 * look.rim
      radius: 31 - look.rim * 0.65
      antialiasing: true
      gradient: Gradient {
        GradientStop { position: 0; color: look.m.mix(look.m.solidBackground, look.m.foreground, 0.16) }
        GradientStop { position: 0.55; color: look.m.solidBackground }
      }
    }
    Shape {
      visible: !look.m.compact
      anchors.fill: parent
      preferredRendererType: Shape.CurveRenderer
      ShapePath {
        fillColor: "transparent"
        strokeColor: Qt.rgba(1, 1, 1, 0.13)
        strokeWidth: 5
        capStyle: ShapePath.RoundCap
        PathSvg { path: "M26,25 Q50,19 74,25" }
      }
    }

    MascotEyes {
      m: look.m
      cy: look.m.phase === "speaking" ? 44 : look.m.compact ? 50 : 47
      w: look.m.compact ? 11 : 9
      h: look.m.compact ? 22 : 20
    }

    Row {
      visible: look.m.phase === "speaking"
      x: 50 - width / 2
      y: 68 - 7
      height: 14
      spacing: look.m.compact ? 4 : 3
      Repeater {
        model: [0.55, 1.0, 0.7]
        Rectangle {
          required property var modelData
          required property int index
          anchors.verticalCenter: parent.verticalCenter
          width: look.m.compact ? 6 : 5
          height: 4 + 10 * modelData * (index === 1 ? look.m.speakPulse : 1.3 - look.m.speakPulse)
          radius: 2.5
          color: look.m.accent
        }
      }
    }

    Rectangle {
      id: workTrack
      visible: look.m.phase === "acting"
      x: 32; y: 66; width: 36; height: look.m.compact ? 6 : 4
      radius: height / 2
      color: look.m.mix(look.m.solidBackground, look.m.accent, 0.3)

      Rectangle {
        id: scan
        x: (workTrack.width - width) / 2
        width: 13; height: workTrack.height
        radius: workTrack.radius
        color: look.m.accent

        SequentialAnimation on x {
          running: workTrack.visible && look.m.animate
          loops: Animation.Infinite
          onStopped: scan.x = (workTrack.width - scan.width) / 2
          NumberAnimation { to: workTrack.width - scan.width; duration: 440; easing.type: Easing.InOutSine }
          NumberAnimation { to: 0; duration: 640; easing.type: Easing.InOutSine }
          NumberAnimation { to: (workTrack.width - scan.width) / 2; duration: 320; easing.type: Easing.OutSine }
        }
      }
    }
  }

  MascotBadge { m: look.m }
  MascotZzz { m: look.m }
}
