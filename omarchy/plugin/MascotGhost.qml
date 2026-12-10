import QtQuick
import QtQuick.Shapes

// Ghost: the friendly ghost in the machine. It floats over a soft shadow with a
// rippling hem, waves hello, turns see-through while it reaches into your apps, and
// when it is off only a pair of glowing eyes is left in the dark.
MascotCanvas {
  id: look
  readonly property string phase: m.phase
  readonly property bool off: phase === "offline"
  readonly property color body: m.bodyColor
  readonly property color ink: m.solidBackground

  property real hover: 0   // 0..1..0 float
  property real wave: 0    // hem ripple, radians
  property real arm: 0     // 0 rest .. 1 raised (waving)

  SequentialAnimation on hover {
    running: look.m.animate && !look.m.compact && !look.off
    loops: Animation.Infinite
    onStopped: look.hover = 0
    NumberAnimation { from: 0; to: 1; duration: 1300; easing.type: Easing.InOutSine }
    NumberAnimation { from: 1; to: 0; duration: 1300; easing.type: Easing.InOutSine }
  }
  NumberAnimation on wave {
    running: look.m.animate && !look.m.compact && !look.off
    from: 0; to: Math.PI * 2
    duration: look.phase === "speaking" || look.phase === "acting" ? 650 : 1500
    loops: Animation.Infinite
    onStopped: look.wave = 0
  }
  SequentialAnimation on arm {
    running: look.m.animate && !look.m.compact && (look.phase === "idle" || look.phase === "speaking")
    loops: Animation.Infinite
    onStopped: look.arm = 0
    PauseAnimation { duration: look.phase === "speaking" ? 200 : 2600 }
    NumberAnimation { to: 1; duration: 160; easing.type: Easing.OutCubic }
    NumberAnimation { to: 0.3; duration: 150; easing.type: Easing.InOutSine }
    NumberAnimation { to: 1; duration: 150; easing.type: Easing.InOutSine }
    NumberAnimation { to: 0; duration: 220; easing.type: Easing.InOutCubic }
  }

  // Shadow on the "floor": shrinks as the ghost floats up.
  MascotSoft {
    visible: !look.m.compact && !look.off
    cx: 50; cy: 97; rx: 21 - look.hover * 4; ry: 3.6
    color: "black"
    strength: 0.4 - look.hover * 0.15
  }

  Item {
    id: ghost
    width: 100; height: 100
    y: -5 * look.hover - look.m.bodyLift

    Item {
      id: sheet
      anchors.fill: parent
      opacity: look.off ? 0.1 : 1
      Behavior on opacity { NumberAnimation { duration: look.m.animate ? 500 : 0; easing.type: Easing.InOutSine } }

      SequentialAnimation on opacity {
        running: look.m.animate && look.phase === "acting"
        loops: Animation.Infinite
        onStopped: sheet.opacity = Qt.binding(function() { return look.off ? 0.1 : 1 })
        NumberAnimation { to: 0.3; duration: 1100; easing.type: Easing.InOutSine }
        NumberAnimation { to: 0.95; duration: 1100; easing.type: Easing.InOutSine }
      }

      MascotSoft {
        visible: !look.m.compact
        cx: 50; cy: 46; rx: 44; ry: 46
        color: look.body
        strength: 0.26
      }

      // Little arms, tucked behind the sheet. The right one waves.
      Repeater {
        model: look.m.compact ? 0 : 2
        Rectangle {
          required property int index
          readonly property bool isRight: index === 1
          x: (isRight ? 82 : 18) - 7; y: 58 - 5
          width: 14; height: 10; radius: 5
          color: look.body
          antialiasing: true
          transform: Rotation {
            origin.x: isRight ? 0 : 14
            origin.y: 5
            angle: (isRight ? 30 : -30) + (isRight ? -1 : 1) * 55 * look.arm * (isRight || look.phase === "speaking" ? 1 : 0)
          }
        }
      }

      Shape {
        anchors.fill: parent
        preferredRendererType: Shape.CurveRenderer
        ShapePath {
          strokeWidth: -1
          strokeColor: "transparent"
          fillGradient: LinearGradient {
            x1: 0; y1: 10; x2: 0; y2: 92
            GradientStop { position: 0; color: look.m.lighter(look.body, 0.4) }
            GradientStop { position: 0.72; color: look.body }
            GradientStop { position: 1; color: look.m.alpha(look.body, 0.6) }
          }
          PathSvg {
            path: {
              var c = Math.cos(look.wave), d = "M20,50 C20,25 34,11 50,11 C66,11 80,25 80,50 L80,82"
              for (var i = 0; i < 5; i++) {
                var sign = i % 2 === 0 ? 1 : -1
                d += " Q" + (74 - 12 * i) + "," + (82 + 10 * sign * c) + " " + (68 - 12 * i) + ",82"
              }
              return d + " Z"
            }
          }
        }
      }

      Rectangle {
        visible: !look.m.compact
        x: 37 - 8; y: 24 - 4.5; width: 16; height: 9; radius: 4.5
        rotation: -25
        color: Qt.rgba(1, 1, 1, 0.45)
      }

      // Rosy cheeks.
      Repeater {
        model: look.m.compact || look.off ? 0 : 2
        Rectangle {
          required property int index
          x: (index === 0 ? 32 : 68) - 5; y: 54 - 3; width: 10; height: 6; radius: 3
          color: look.m.alpha(look.m.urgent, 0.35)
        }
      }

      // Mouth.
      Rectangle {
        visible: !look.m.compact && (look.phase === "idle" || look.phase === "listening" || look.phase === "speaking")
        readonly property real rx: look.phase === "idle" ? 3 : look.phase === "listening" ? 4.5 : 5
        readonly property real ry: look.phase === "idle" ? 3.4 : look.phase === "listening" ? 6 : 5 * (0.35 + 0.75 * look.m.speakPulse)
        x: 50 - rx; y: 58 - ry
        width: rx * 2; height: ry * 2; radius: Math.min(rx, ry)
        color: look.ink
      }
      Shape {
        visible: !look.m.compact && (look.phase === "thinking" || look.phase === "acting" || look.phase === "confirming")
        anchors.fill: parent
        preferredRendererType: Shape.CurveRenderer
        ShapePath {
          fillColor: "transparent"
          strokeColor: look.ink
          strokeWidth: 2.7
          capStyle: ShapePath.RoundCap
          PathSvg {
            path: look.phase === "thinking" ? "M43,58 Q46.5,55 50,58 T57,58"
                : look.phase === "acting" ? "M45,58 L55,58" : "M45,60 Q50,56 55,60"
          }
        }
      }
    }

    // Eyes stay lit when the rest of the ghost fades out.
    MascotEyes {
      m: look.m
      phase: look.off ? "idle" : look.phase
      leftX: 40; rightX: 60; cy: 44
      w: look.m.compact ? 11 : 8.5
      h: look.m.compact ? 17 : 13.5
      color: look.off ? (look.m.light ? look.m.foreground : look.m.lighter(look.m.foreground, 0.2)) : look.ink
      glow: look.off && !look.m.compact
      catchlight: true
    }
  }

  MascotBadge { m: look.m }
}
