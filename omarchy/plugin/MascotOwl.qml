import QtQuick
import QtQuick.Shapes

// Owl: a little owl familiar. Its ear tufts perk up when you speak, it tilts its head
// right round while thinking, flaps its wings while it works, gives you a sideways
// look before anything risky, and tucks in to sleep on its perch when it is off.
MascotCanvas {
  id: look
  readonly property string phase: m.phase
  readonly property bool off: phase === "offline"
  readonly property bool tiny: m.compact

  // Plumage keeps the same light-over-dark shading on any theme: warm feathers shaded
  // toward the theme's dark end, cream facial discs from its light end.
  readonly property color hi: m.light ? m.solidBackground : m.foreground
  readonly property color lo: m.light ? m.foreground : m.solidBackground

  // 0 awake .. 1 asleep: dims the owl and droops the head.
  property real sleep: off ? 1 : 0
  Behavior on sleep { NumberAnimation { duration: look.m.animate ? 650 : 0; easing.type: Easing.InOutSine } }
  function tone(c) { return m.mix(c, m.solidBackground, sleep * 0.45) }

  readonly property color owl: tone(m.mix(m.warm, lo, 0.5))
  readonly property color owlHi: tone(m.mix(m.warm, hi, 0.3))
  readonly property color owlLo: tone(m.mix(m.warm, lo, 0.64))
  readonly property color belly: tone(m.mix(m.warm, hi, 0.72))
  readonly property color disc: tone(m.mix(hi, m.warm, 0.14))
  readonly property color beak: tone(m.mix(m.warm, Qt.rgba(0, 0, 0, 1), 0.3))
  readonly property color ink: Qt.rgba(0.07, 0.07, 0.08, 1)
  property color irisBase: phase === "listening" ? m.accent : phase === "confirming" ? m.urgent : m.lighter(m.warm, 0.2)
  Behavior on irisBase { ColorAnimation { duration: look.m.animate ? 220 : 0 } }
  readonly property color iris: tone(irisBase)

  property real tilt: phase === "confirming" ? 16 : off ? -4 : (phase === "thinking" ? 0 : m.gazeX * 5)
  Behavior on tilt { NumberAnimation { duration: look.m.animate ? 420 : 0; easing.type: Easing.OutBack; easing.overshoot: 1.4 } }
  property real thinkTilt: 0  // the slow side-to-side ponder
  property real perk: phase === "listening" ? 1 : 0
  Behavior on perk { NumberAnimation { duration: look.m.animate ? 320 : 0; easing.type: Easing.OutBack; easing.overshoot: 2 } }
  property real twitch: 0     // idle: a tuft flicks now and then
  property real wing: 0       // 0 folded .. 1 raised
  property real eyeScale: phase === "listening" ? 1.1 : 1
  Behavior on eyeScale { NumberAnimation { duration: look.m.animate ? 220 : 0; easing.type: Easing.OutBack } }
  property real bigEye: phase === "confirming" ? 1.15 : 1
  Behavior on bigEye { NumberAnimation { duration: look.m.animate ? 260 : 0; easing.type: Easing.OutBack; easing.overshoot: 2 } }
  property real lidBase: off ? 1 : phase === "acting" ? 0.5 : 0
  Behavior on lidBase { NumberAnimation { duration: look.m.animate ? 260 : 0; easing.type: Easing.InOutCubic } }
  property real lowLid: phase === "speaking" ? 0.34 : 0
  Behavior on lowLid { NumberAnimation { duration: look.m.animate ? 200 : 0; easing.type: Easing.OutCubic } }
  property real lidTilt: phase === "acting" ? 12 : 0
  Behavior on lidTilt { NumberAnimation { duration: look.m.animate ? 200 : 0; easing.type: Easing.OutCubic } }
  readonly property real blinkLid: phase === "idle" || phase === "thinking" ? (1 - m.blinkFactor) / 0.92 : 0
  readonly property real beakOpen: phase === "speaking" ? Math.max(0, (m.speakPulse - 0.25) / 0.75) * 4.4 : 0

  SequentialAnimation on thinkTilt {
    id: ponder
    running: look.m.animate && !look.tiny && look.phase === "thinking"
    loops: Animation.Infinite
    onStopped: settleTilt.start()
    NumberAnimation { to: -16; duration: 750; easing.type: Easing.InOutSine }
    PauseAnimation { duration: 450 }
    NumberAnimation { to: 12; duration: 660; easing.type: Easing.InOutSine }
    PauseAnimation { duration: 540 }
    NumberAnimation { to: 0; duration: 600; easing.type: Easing.InOutSine }
  }
  NumberAnimation { id: settleTilt; target: look; property: "thinkTilt"; to: 0; duration: look.m.animate ? 300 : 0; easing.type: Easing.OutCubic }

  SequentialAnimation on wing {
    running: look.m.animate && !look.tiny && look.phase === "acting"
    loops: Animation.Infinite
    onStopped: settleWing.start()
    NumberAnimation { to: 1; duration: 220; easing.type: Easing.InOutSine }
    NumberAnimation { to: 0; duration: 220; easing.type: Easing.InOutSine }
  }
  NumberAnimation { id: settleWing; target: look; property: "wing"; to: 0; duration: look.m.animate ? 200 : 0; easing.type: Easing.OutCubic }

  SequentialAnimation on twitch {
    running: look.m.animate && !look.tiny && look.phase === "idle"
    loops: Animation.Infinite
    onStopped: look.twitch = 0
    PauseAnimation { duration: 3900 }
    NumberAnimation { to: 1; duration: 90; easing.type: Easing.OutCubic }
    NumberAnimation { to: 0.2; duration: 110; easing.type: Easing.InOutSine }
    NumberAnimation { to: 0.8; duration: 90; easing.type: Easing.InOutSine }
    NumberAnimation { to: 0; duration: 260; easing.type: Easing.OutCubic }
  }

  function n(v) { return Math.round(v * 100) / 100 }
  // A rounded blob through four cubic quarters: k 0.55 is an ellipse, higher is squarer.
  // `drop` lowers the widest point (an egg, wider below).
  function blob(cx, cy, rx, ry, k, drop) {
    var kx = rx * k, ky = ry * k, my = cy + (drop || 0)
    return "M" + n(cx) + "," + n(cy - ry)
      + " C" + n(cx + kx) + "," + n(cy - ry) + " " + n(cx + rx) + "," + n(my - ky) + " " + n(cx + rx) + "," + n(my)
      + " C" + n(cx + rx) + "," + n(my + ky) + " " + n(cx + kx) + "," + n(cy + ry) + " " + n(cx) + "," + n(cy + ry)
      + " C" + n(cx - kx) + "," + n(cy + ry) + " " + n(cx - rx) + "," + n(my + ky) + " " + n(cx - rx) + "," + n(my)
      + " C" + n(cx - rx) + "," + n(my - ky) + " " + n(cx - kx) + "," + n(cy - ry) + " " + n(cx) + "," + n(cy - ry) + " Z"
  }

  MascotSoft {
    visible: !look.tiny
    cx: 50; cy: 95; rx: 24 - look.m.bodyLift * 0.5; ry: 3.6
    color: "black"
    strength: 0.34 - look.m.bodyLift * 0.015
  }

  Item {
    id: owlBody
    width: 100; height: 100
    y: -look.m.bodyLift
    transform: Scale {
      origin.x: 50; origin.y: 92
      xScale: 1 + 0.012 * look.m.breath
      yScale: 1 + 0.02 * look.m.breath
    }

    MascotSoft {
      visible: !look.tiny
      cx: 50; cy: 56; rx: 46; ry: 44
      color: look.m.warm
      strength: 0.12 * (1 - look.sleep)
    }

    // Talons.
    Shape {
      visible: !look.tiny
      anchors.fill: parent
      preferredRendererType: Shape.CurveRenderer
      ShapePath {
        fillColor: "transparent"
        strokeColor: look.beak
        strokeWidth: 2.4
        capStyle: ShapePath.RoundCap
        PathSvg { path: "M41,89.5 L38.5,94.5 M44,90.5 L44,95.5 M47,89.5 L49.5,94.5 M53,89.5 L50.5,94.5 M56,90.5 L56,95.5 M59,89.5 L61.5,94.5" }
      }
    }

    // Wings, hinged at the shoulder: they beat while Omi is busy.
    Repeater {
      model: look.tiny ? 0 : 2
      Item {
        id: wingItem
        required property int index
        readonly property real side: index === 0 ? -1 : 1
        readonly property real wx: 50 + side * 24
        width: 100; height: 100
        transform: Rotation { origin.x: 50 + wingItem.side * 20; origin.y: 52; angle: -wingItem.side * 34 * look.wing }
        Shape {
          anchors.fill: parent
          preferredRendererType: Shape.CurveRenderer
          transform: Rotation { origin.x: wingItem.wx; origin.y: 68; angle: -wingItem.side * 14 }
          ShapePath {
            strokeWidth: -1
            strokeColor: "transparent"
            fillGradient: LinearGradient {
              x1: 0; y1: 50; x2: 0; y2: 88
              GradientStop { position: 0; color: look.owl }
              GradientStop { position: 1; color: look.owlLo }
            }
            PathSvg { path: look.blob(wingItem.wx, 68, 9, 19, 0.55, 3) }
          }
          ShapePath {
            fillColor: "transparent"
            strokeColor: look.m.alpha(look.owlLo, 0.9)
            strokeWidth: 1.1
            capStyle: ShapePath.RoundCap
            PathSvg {
              path: {
                var x = wingItem.wx
                return "M" + (x - 4.5) + ",76 Q" + x + ",79 " + (x + 4.5) + ",76 M" + (x - 3.5) + ",81 Q" + x + ",84 " + (x + 3.5) + ",81"
              }
            }
          }
        }
      }
    }

    // Body.
    Shape {
      anchors.fill: parent
      preferredRendererType: Shape.CurveRenderer
      ShapePath {
        strokeWidth: -1
        strokeColor: "transparent"
        fillGradient: RadialGradient {
          centerX: 44.8; centerY: 58; centerRadius: 40
          focalX: 44.8; focalY: 58
          GradientStop { position: 0; color: look.owlHi }
          GradientStop { position: 1; color: look.owl }
        }
        PathSvg { path: look.tiny ? look.blob(50, 68, 30, 27, 0.56, 2) : look.blob(50, 68, 26, 24, 0.56, 2) }
      }
    }

    // Belly with feather scallops.
    Shape {
      visible: !look.tiny
      anchors.fill: parent
      preferredRendererType: Shape.CurveRenderer
      ShapePath {
        strokeWidth: -1
        strokeColor: "transparent"
        fillGradient: LinearGradient {
          x1: 0; y1: 59; x2: 0; y2: 89
          GradientStop { position: 0; color: look.m.alpha(look.belly, 0.95) }
          GradientStop { position: 1; color: look.m.alpha(look.m.mix(look.belly, look.owl, 0.35), 0.9) }
        }
        PathSvg { path: look.blob(50, 74.5, 15, 15, 0.56, 1) }
      }
      ShapePath {
        fillColor: "transparent"
        strokeColor: look.m.alpha(look.owl, 0.6)
        strokeWidth: 1.4
        capStyle: ShapePath.RoundCap
        PathSvg { path: "M43,68 Q46,71.6 49,68 M51,68 Q54,71.6 57,68 M47,75 Q50,78.6 53,75 M43,81 Q46,84.6 49,81 M51,81 Q54,84.6 57,81" }
      }
    }

    // Head: tilts from the neck.
    Item {
      id: head
      width: 100; height: 100
      y: 3 * look.sleep
      transform: Rotation { origin.x: 50; origin.y: 62; angle: look.tilt + look.thinkTilt }

      // Ear tufts: they perk up and out when listening.
      Repeater {
        model: 2
        Shape {
          id: tuft
          required property int index
          readonly property real side: index === 0 ? -1 : 1
          anchors.fill: parent
          preferredRendererType: Shape.CurveRenderer
          transform: [
            Rotation {
              origin.x: 50 + tuft.side * 20; origin.y: 24
              angle: tuft.side * (12 * look.perk + (tuft.side > 0 ? 9 * look.twitch : 0))
            },
            Translate { y: -2 * look.perk }
          ]
          ShapePath {
            strokeWidth: -1
            strokeColor: "transparent"
            fillGradient: LinearGradient {
              x1: 0; y1: look.tiny ? 4 : 7; x2: 0; y2: 28
              GradientStop { position: 0; color: look.owlLo }
              GradientStop { position: 1; color: look.owl }
            }
            PathSvg {
              path: {
                var s = tuft.side, tip = look.tiny ? 4 : 7
                return "M" + (50 + s * 28) + ",30 Q" + (50 + s * 32.5) + ",18 " + (50 + s * 30) + "," + tip
                  + " Q" + (50 + s * 20) + ",12 " + (50 + s * 11) + ",20 Z"
              }
            }
          }
        }
      }

      Shape {
        anchors.fill: parent
        preferredRendererType: Shape.CurveRenderer
        ShapePath {
          strokeWidth: -1
          strokeColor: "transparent"
          fillGradient: RadialGradient {
            centerX: 44; centerY: 27; centerRadius: 44
            focalX: 44; focalY: 27
            GradientStop { position: 0; color: look.owlHi }
            GradientStop { position: 1; color: look.owl }
          }
          PathSvg { path: look.tiny ? look.blob(50, 40, 33, 27, 0.6, 1.5) : look.blob(50, 40, 30, 25, 0.6, 1.5) }
        }
        ShapePath {
          fillColor: "transparent"
          strokeColor: look.tiny ? "transparent" : Qt.rgba(1, 1, 1, 0.22 * (1 - look.sleep))
          strokeWidth: 1.5
          capStyle: ShapePath.RoundCap
          PathSvg { path: "M33,19.5 Q50,13 67,19.5" }
        }
      }

      // Facial discs.
      Repeater {
        model: 2
        Shape {
          id: discShape
          required property int index
          readonly property real dx: index === 0 ? 36 : 64
          readonly property real r: look.tiny ? 15 : 14
          anchors.fill: parent
          preferredRendererType: Shape.CurveRenderer
          ShapePath {
            strokeWidth: look.tiny ? -1 : 0.9
            strokeColor: look.tiny ? "transparent" : look.m.mix(look.disc, look.owlLo, 0.45)
            fillGradient: RadialGradient {
              centerX: discShape.dx; centerY: 40; centerRadius: discShape.r
              focalX: discShape.dx; focalY: 40
              GradientStop { position: 0; color: look.m.lighter(look.disc, 0.25) }
              GradientStop { position: 0.72; color: look.disc }
              GradientStop { position: 1; color: look.m.mix(look.disc, look.owl, 0.3) }
            }
            PathAngleArc { centerX: discShape.dx; centerY: 40; radiusX: discShape.r; radiusY: discShape.r; startAngle: 0; sweepAngle: 360 }
          }
        }
      }

      // Eyes: iris, a pupil that follows the gaze, and lids that blink, narrow and close.
      Repeater {
        model: 2
        Item {
          id: eye
          required property int index
          readonly property real ex: index === 0 ? 36 : 64
          readonly property real ir: 9.5 * look.eyeScale * (index === 1 ? look.bigEye : 1)
          readonly property real pr: (look.phase === "listening" ? 6.2 : 5) * (look.tiny ? 0.8 : 1) * (index === 1 ? look.bigEye : 1)
          readonly property real lidR: ir + 1.2
          readonly property real cover: Math.min(1, Math.max(look.lidBase, look.blinkLid))
          readonly property real reach: Math.max(0, ir - pr - 0.8)
          readonly property real px: Math.max(-reach, Math.min(reach, look.m.gazeX * 4.2))
          readonly property real py: Math.max(-reach, Math.min(reach, look.m.gazeY * 3.4))
          width: 100; height: 100
          transform: Rotation { origin.x: eye.ex; origin.y: 40; angle: (eye.index === 0 ? 1 : -1) * look.lidTilt }

          MascotSoft {
            visible: !look.tiny
            cx: eye.ex; cy: 40.6; rx: eye.ir * 1.45
            color: look.owlLo
            strength: 0.3
          }

          Shape {
            anchors.fill: parent
            preferredRendererType: Shape.CurveRenderer
            ShapePath {
              strokeWidth: look.tiny ? -1 : 0.8
              strokeColor: look.tiny ? "transparent" : look.m.darker(look.iris, 0.5)
              fillGradient: RadialGradient {
                centerX: eye.ex; centerY: 41; centerRadius: eye.ir
                focalX: eye.ex; focalY: 41
                GradientStop { position: 0; color: look.m.lighter(look.iris, 0.3) }
                GradientStop { position: 0.6; color: look.iris }
                GradientStop { position: 1; color: look.m.darker(look.iris, 0.28) }
              }
              PathAngleArc { centerX: eye.ex; centerY: 40; radiusX: eye.ir; radiusY: eye.ir; startAngle: 0; sweepAngle: 360 }
            }
          }

          Item {
            x: eye.px; y: eye.py
            width: 100; height: 100
            Behavior on x { enabled: look.m.animate && look.phase !== "thinking"; NumberAnimation { duration: 140; easing.type: Easing.OutCubic } }
            Behavior on y { enabled: look.m.animate && look.phase !== "thinking"; NumberAnimation { duration: 140; easing.type: Easing.OutCubic } }
            Rectangle {
              x: eye.ex - eye.pr; y: 40 - eye.pr
              width: eye.pr * 2; height: width; radius: width / 2
              color: look.ink
              antialiasing: true
            }
            Rectangle {
              visible: !look.tiny
              readonly property real r: eye.pr * 0.38
              x: eye.ex - 2.2 - r; y: 37.6 - r
              width: r * 2; height: width; radius: r
              antialiasing: true
              color: "white"
              opacity: 0.92
            }
            Rectangle {
              visible: !look.tiny
              x: eye.ex + 2.1 - 0.75; y: 42.4 - 0.75
              width: 1.5; height: 1.5; radius: 0.75
              color: "white"
              opacity: 0.55
            }
          }

          // Upper lid: a cap of the disc colour sliding down over the eye.
          Shape {
            visible: eye.cover > 0.01
            anchors.fill: parent
            preferredRendererType: Shape.CurveRenderer
            ShapePath {
              strokeWidth: -1
              strokeColor: "transparent"
              fillColor: look.disc
              PathSvg {
                path: {
                  var R = eye.lidR, x = eye.ex, f = Math.max(0.02, eye.cover)
                  if (f >= 0.995) return look.blob(x, 40, R, R, 0.5523, 0)
                  var h = -R + 2 * R * f, w = Math.sqrt(R * R - h * h), b = R * 0.18 * (w / R)
                  return "M" + look.n(x - w) + "," + look.n(40 + h) + " A" + look.n(R) + "," + look.n(R) + " 0 " + (f > 0.5 ? 1 : 0) + " 1 "
                    + look.n(x + w) + "," + look.n(40 + h) + " Q" + look.n(x) + "," + look.n(40 + h + b) + " " + look.n(x - w) + "," + look.n(40 + h) + " Z"
                }
              }
            }
            ShapePath {
              fillColor: "transparent"
              strokeColor: look.tiny || eye.cover >= 0.995 ? "transparent" : look.m.mix(look.disc, look.owlLo, 0.55)
              strokeWidth: 1
              capStyle: ShapePath.RoundCap
              PathSvg {
                path: {
                  var R = eye.lidR, x = eye.ex, f = Math.min(0.99, Math.max(0.02, eye.cover))
                  var h = -R + 2 * R * f, w = Math.sqrt(R * R - h * h) * 0.92, b = R * 0.18 * (w / R)
                  return "M" + look.n(x - w) + "," + look.n(40 + h) + " Q" + look.n(x) + "," + look.n(40 + h + b * 2) + " " + look.n(x + w) + "," + look.n(40 + h)
                }
              }
            }
          }

          // Lower lid: pushes up into a happy squint while talking.
          Shape {
            visible: look.lowLid > 0.01
            anchors.fill: parent
            preferredRendererType: Shape.CurveRenderer
            ShapePath {
              strokeWidth: -1
              strokeColor: "transparent"
              fillColor: look.disc
              PathSvg {
                path: {
                  var R = eye.lidR, x = eye.ex, g = Math.max(0.02, look.lowLid)
                  var h = R - 2 * R * g, w = Math.sqrt(R * R - h * h)
                  return "M" + look.n(x - w) + "," + look.n(40 + h) + " A" + look.n(R) + "," + look.n(R) + " 0 0 0 "
                    + look.n(x + w) + "," + look.n(40 + h) + " Q" + look.n(x) + "," + look.n(40 + h - R * 0.36) + " " + look.n(x - w) + "," + look.n(40 + h) + " Z"
                }
              }
            }
          }

          // Asleep: a closed, contented curve.
          Shape {
            visible: look.sleep > 0.5
            opacity: (look.sleep - 0.5) * 2
            anchors.fill: parent
            preferredRendererType: Shape.CurveRenderer
            ShapePath {
              fillColor: "transparent"
              strokeColor: look.m.mix(look.ink, look.disc, 0.25)
              strokeWidth: look.tiny ? 4.5 : 2.6
              capStyle: ShapePath.RoundCap
              PathSvg { path: "M" + (eye.ex - 8) + ",41 Q" + eye.ex + ",47 " + (eye.ex + 8) + ",41" }
            }
          }
        }
      }

      // Beak: the lower half drops with the voice.
      Rectangle {
        visible: !look.tiny && look.beakOpen > 0.2
        x: 47; y: 49.6
        width: 6; height: 3 + look.beakOpen
        radius: 3
        color: look.m.mix(look.ink, look.m.urgent, 0.25)
      }
      Shape {
        visible: !look.tiny
        anchors.fill: parent
        preferredRendererType: Shape.CurveRenderer
        transform: Translate { y: look.beakOpen }
        ShapePath {
          strokeWidth: -1
          strokeColor: "transparent"
          fillColor: look.m.darker(look.beak, 0.28)
          PathSvg { path: "M46.4,50.6 Q50,49.6 53.6,50.6 Q52.3,54.6 50,57 Q47.7,54.6 46.4,50.6 Z" }
        }
      }
      Shape {
        anchors.fill: parent
        preferredRendererType: Shape.CurveRenderer
        ShapePath {
          strokeWidth: -1
          strokeColor: "transparent"
          fillGradient: LinearGradient {
            x1: 0; y1: 46; x2: 0; y2: 55.6
            GradientStop { position: 0; color: look.m.lighter(look.beak, 0.18) }
            GradientStop { position: 1; color: look.m.darker(look.beak, 0.12) }
          }
          PathSvg { path: look.tiny ? "M44.5,46.5 Q50,45 55.5,46.5 Q53.8,52 50,57 Q46.2,52 44.5,46.5 Z" : "M45.2,47 Q50,45.4 54.8,47 Q53.4,51.6 50,55.6 Q46.6,51.6 45.2,47 Z" }
        }
        ShapePath {
          fillColor: "transparent"
          strokeColor: look.tiny ? "transparent" : Qt.rgba(1, 1, 1, 0.35 * (1 - look.sleep))
          strokeWidth: 0.9
          capStyle: ShapePath.RoundCap
          PathSvg { path: "M48.4,47.6 Q49.4,50.4 49.9,52.6" }
        }
      }
    }
  }

  MascotBadge { m: look.m }
  MascotZzz { m: look.m; originX: 80; originY: 20 }
}
