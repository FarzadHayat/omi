import QtQuick
import QtQuick.Shapes

// Cat: a Cheshire-flavoured familiar. It gives you the slow blink (cat for "I trust
// you"), its slit pupils go round when you talk to it, its tail swishes faster while
// it thinks, it pounces on tasks, and when it is off it fades away until only the grin
// is left.
MascotCanvas {
  id: look
  readonly property string phase: m.phase
  readonly property bool off: phase === "offline"
  readonly property bool tiny: m.compact
  readonly property bool live: m.animate && !m.compact

  readonly property color ink: "#17171b"
  readonly property color white: Qt.rgba(1, 1, 1, 1)
  // Off, the cat sinks into the background until only the grin is left. Mixing the
  // colours (not opacity) keeps overlapping parts from showing through each other.
  property real fade: off ? 0.84 : 0
  Behavior on fade { NumberAnimation { duration: look.m.animate ? 600 : 0; easing.type: Easing.InOutSine } }
  function sink(c) { return m.mix(c, m.solidBackground, fade) }
  readonly property color fur: sink(m.mix(m.foreground, m.solidBackground, 0.54))
  readonly property color furHi: sink(m.mix(m.foreground, m.solidBackground, 0.34))
  readonly property color furLo: sink(m.mix(m.foreground, m.solidBackground, 0.7))
  readonly property color pink: sink(m.mix(m.urgent, white, 0.45))
  // Yellow-green cat eyes: the theme's warm yellow, nudged toward green.
  readonly property color catEye: {
    var w = m.warm
    var h = w.hslHue < 0 ? 0.2 : (w.hslHue + 0.075) % 1
    return Qt.hsla(h, Math.max(0.55, w.hslSaturation), Math.min(0.62, Math.max(0.5, w.hslLightness)), 1)
  }
  property color iris: phase === "listening" ? m.accent : phase === "confirming" ? m.urgent : catEye
  Behavior on iris { ColorAnimation { duration: look.m.animate ? 250 : 0 } }

  // Eyes: the slow blink in idle, the quick shared blink while it thinks or asks,
  // narrowed to hunt when it acts. Pupils open round when it listens.
  property real slowBlink: 1
  property real squint: phase === "acting" ? 0.6 : 1
  Behavior on squint { NumberAnimation { duration: look.m.animate ? 220 : 0; easing.type: Easing.OutCubic } }
  readonly property real eyeOpen: squint * (phase === "idle" ? slowBlink
                                          : phase === "thinking" || phase === "confirming" ? m.blinkFactor : 1)
  property real dilate: phase === "listening" ? 1 : 0
  Behavior on dilate { NumberAnimation { duration: look.m.animate ? 260 : 0; easing.type: Easing.OutCubic } }
  property real pupilX: m.gazeX * 3.4
  property real pupilY: m.gazeY * 1.4
  Behavior on pupilX { enabled: look.phase !== "thinking"; NumberAnimation { duration: 140; easing.type: Easing.OutCubic } }
  Behavior on pupilY { enabled: look.phase !== "thinking"; NumberAnimation { duration: 140; easing.type: Easing.OutCubic } }

  property real tail: 0      // degrees, swishes up
  property real whisk: 0     // degrees, a twitch now and then
  property real flick: 0     // 0..1 an idle ear flick
  property real popX: 1      // the pounce: squash, then leap
  property real popY: 1
  property real lift: 0
  property real cheshire: 0.85  // the grin's shimmer while the rest is gone

  readonly property real swishHalf: phase === "thinking" || phase === "acting" ? 450 : 1600
  onSwishHalfChanged: if (tailAnim.running) tailAnim.restart()

  function ell(cx, cy, rx, ry) {
    return "M" + (cx - rx) + "," + cy + " A" + rx + "," + ry + " 0 1,0 " + (cx + rx) + "," + cy
         + " A" + rx + "," + ry + " 0 1,0 " + (cx - rx) + "," + cy + " Z"
  }

  SequentialAnimation {
    running: look.live && look.phase === "idle"
    loops: Animation.Infinite
    onStopped: look.slowBlink = 1
    PauseAnimation { duration: 4300 }
    NumberAnimation { target: look; property: "slowBlink"; to: 0.08; duration: 340; easing.type: Easing.InOutSine }
    PauseAnimation { duration: 460 }
    NumberAnimation { target: look; property: "slowBlink"; to: 1; duration: 680; easing.type: Easing.InOutSine }
  }
  SequentialAnimation {
    id: tailAnim
    running: look.live && !look.off
    loops: Animation.Infinite
    onStopped: look.tail = 0
    NumberAnimation { target: look; property: "tail"; to: -18; duration: look.swishHalf; easing.type: Easing.InOutSine }
    NumberAnimation { target: look; property: "tail"; to: 0; duration: look.swishHalf; easing.type: Easing.InOutSine }
  }
  SequentialAnimation {
    running: look.live && !look.off
    loops: Animation.Infinite
    onStopped: look.whisk = 0
    PauseAnimation { duration: 2550 }
    NumberAnimation { target: look; property: "whisk"; to: -6; duration: 150; easing.type: Easing.OutCubic }
    NumberAnimation { target: look; property: "whisk"; to: 5; duration: 150; easing.type: Easing.InOutSine }
    NumberAnimation { target: look; property: "whisk"; to: 0; duration: 150; easing.type: Easing.OutCubic }
  }
  SequentialAnimation {
    running: look.live && look.phase === "idle"
    loops: Animation.Infinite
    onStopped: look.flick = 0
    PauseAnimation { duration: 3100 }
    NumberAnimation { target: look; property: "flick"; to: 1; duration: 90; easing.type: Easing.OutCubic }
    NumberAnimation { target: look; property: "flick"; to: 0; duration: 380; easing.type: Easing.OutBack; easing.overshoot: 2.5 }
    PauseAnimation { duration: 2400 }
  }
  SequentialAnimation {
    running: look.live && look.phase === "acting"
    loops: Animation.Infinite
    onStopped: { look.popX = 1; look.popY = 1; look.lift = 0 }
    ParallelAnimation {  // crouch
      NumberAnimation { target: look; property: "popX"; to: 1.05; duration: 450; easing.type: Easing.InOutSine }
      NumberAnimation { target: look; property: "popY"; to: 0.88; duration: 450; easing.type: Easing.InOutSine }
    }
    ParallelAnimation {  // leap
      NumberAnimation { target: look; property: "popX"; to: 0.97; duration: 260; easing.type: Easing.OutCubic }
      NumberAnimation { target: look; property: "popY"; to: 1.06; duration: 260; easing.type: Easing.OutCubic }
      NumberAnimation { target: look; property: "lift"; to: -10; duration: 260; easing.type: Easing.OutCubic }
    }
    ParallelAnimation {  // land
      NumberAnimation { target: look; property: "popX"; to: 1.03; duration: 220; easing.type: Easing.InCubic }
      NumberAnimation { target: look; property: "popY"; to: 0.95; duration: 220; easing.type: Easing.InCubic }
      NumberAnimation { target: look; property: "lift"; to: 0; duration: 220; easing.type: Easing.InCubic }
    }
    ParallelAnimation {
      NumberAnimation { target: look; property: "popX"; to: 1; duration: 160; easing.type: Easing.OutCubic }
      NumberAnimation { target: look; property: "popY"; to: 1; duration: 160; easing.type: Easing.OutCubic }
    }
    PauseAnimation { duration: 210 }
  }
  SequentialAnimation on cheshire {
    running: look.live && look.off
    loops: Animation.Infinite
    NumberAnimation { to: 0.62; duration: 1800; easing.type: Easing.InOutSine }
    NumberAnimation { to: 0.92; duration: 1800; easing.type: Easing.InOutSine }
  }

  // Shadow on the floor: shrinks as the cat leaps.
  MascotSoft {
    visible: !look.tiny && !look.off
    cx: 50; cy: 96.5; rx: 27 + look.lift * 0.6; ry: 3.4
    color: "black"
    strength: 0.3 + look.lift * 0.015
  }

  Item {
    id: cat
    width: 100; height: 100
    y: (look.phase === "listening" || look.phase === "thinking" || look.phase === "speaking" ? -3.5 * look.m.bob : 0) + look.lift
    readonly property real breathe: look.phase === "idle" || look.off ? 1 + 0.018 * look.m.breath : 1
    transform: Scale { origin.x: 50; origin.y: 95; xScale: look.popX * cat.breathe; yScale: look.popY * cat.breathe }

    Item {
      id: coat
      anchors.fill: parent

      // Tail, behind the body; the tip lags a little as it swishes.
      Shape {
        visible: !look.tiny
        anchors.fill: parent
        preferredRendererType: Shape.CurveRenderer
        transform: Rotation { origin.x: 72; origin.y: 88; angle: look.tail }
        ShapePath {
          fillColor: "transparent"
          strokeColor: look.furLo
          strokeWidth: 7
          capStyle: ShapePath.RoundCap
          PathSvg { path: "M72,88 C92,88 " + (94 + look.tail * 0.12) + ",66 " + (84 + look.tail * 0.2) + ",58" }
        }
      }

      // Body and paws.
      Shape {
        visible: !look.tiny
        anchors.fill: parent
        preferredRendererType: Shape.CurveRenderer
        ShapePath {
          strokeWidth: -1
          strokeColor: "transparent"
          fillGradient: LinearGradient {
            x1: 0; y1: 71; x2: 0; y2: 97
            GradientStop { position: 0; color: look.m.mix(look.fur, look.furLo, 0.45) }
            GradientStop { position: 1; color: look.furLo }
          }
          PathSvg { path: look.ell(50, 84, 26, 13) }
        }
        ShapePath {
          strokeWidth: -1
          strokeColor: "transparent"
          fillColor: look.furHi
          PathSvg { path: look.ell(42, 94, 6, 3.6) + " " + look.ell(58, 94, 6, 3.6) }
        }
        ShapePath {
          fillColor: "transparent"
          strokeColor: look.furLo
          strokeWidth: 0.9
          capStyle: ShapePath.RoundCap
          PathSvg { path: "M40.5,92.6 L40.5,95.2 M43.5,92.6 L43.5,95.2 M56.5,92.6 L56.5,95.2 M59.5,92.6 L59.5,95.2" }
        }
      }

      // Ears: forward when listening, relaxed out when off, one turned back while it asks.
      Repeater {
        model: 2
        Shape {
          id: ear
          required property int index
          readonly property bool isRight: index === 1
          readonly property real tipY: look.tiny ? 6 : 10
          property real out: {
            if (look.phase === "listening") return -9
            if (look.off) return 14
            if (look.phase === "confirming" && isRight) return 28
            return 0
          }
          Behavior on out { NumberAnimation { duration: look.m.animate ? 340 : 0; easing.type: Easing.OutBack; easing.overshoot: 1.8 } }
          property real up: look.phase === "listening" ? -2 : 0
          Behavior on up { NumberAnimation { duration: look.m.animate ? 300 : 0; easing.type: Easing.OutCubic } }
          readonly property real turn: out + (isRight ? 0 : look.flick * 12)

          function px(x) { return isRight ? 100 - x : x }
          // A triangle with a softly rounded tip.
          function tri(bx, by, tx, ty, cx, cy) {
            return "M" + px(bx) + "," + by
                 + " L" + px(bx + (tx - bx) * 0.82) + "," + (by + (ty - by) * 0.82)
                 + " Q" + px(tx) + "," + ty + " " + px(tx + (cx - tx) * 0.14) + "," + (ty + (cy - ty) * 0.14)
                 + " L" + px(cx) + "," + cy + " Z"
          }

          anchors.fill: parent
          preferredRendererType: Shape.CurveRenderer
          transform: [
            Rotation { origin.x: ear.px(32); origin.y: 36; angle: ear.isRight ? ear.turn : -ear.turn },
            Translate { y: ear.up }
          ]
          ShapePath {
            strokeWidth: -1
            strokeColor: "transparent"
            fillGradient: LinearGradient {
              x1: ear.px(22); y1: ear.tipY; x2: ear.px(32); y2: 42
              GradientStop { position: 0; color: look.m.mix(look.fur, look.furLo, 0.4) }
              GradientStop { position: 1; color: look.fur }
            }
            PathSvg { path: ear.tri(18, 44, 22, ear.tipY, 44, 30) }
          }
          ShapePath {
            strokeWidth: -1
            strokeColor: "transparent"
            fillGradient: LinearGradient {
              x1: ear.px(25); y1: 18; x2: ear.px(30); y2: 34
              GradientStop { position: 0; color: look.m.alpha(look.pink, look.tiny ? 0 : 0.85) }
              GradientStop { position: 1; color: look.m.alpha(look.pink, look.tiny ? 0 : 0.45) }
            }
            PathSvg { path: ear.tri(23, 36, 25, 18, 37, 30) }
          }
        }
      }

      // Head, lit from the top left, with whisker pads and forehead stripes.
      Shape {
        anchors.fill: parent
        preferredRendererType: Shape.CurveRenderer
        ShapePath {
          strokeWidth: -1
          strokeColor: "transparent"
          fillGradient: RadialGradient {
            centerX: 42; centerY: 36; centerRadius: 46
            focalX: 42; focalY: 36
            GradientStop { position: 0; color: look.furHi }
            GradientStop { position: 0.75; color: look.fur }
            GradientStop { position: 1; color: look.m.mix(look.fur, look.furLo, 0.35) }
          }
          PathSvg { path: look.tiny ? look.ell(50, 50, 34, 28) : look.ell(50, 50, 31, 25) }
        }
      }
      Shape {
        visible: !look.tiny
        anchors.fill: parent
        preferredRendererType: Shape.CurveRenderer
        ShapePath {
          strokeWidth: -1
          strokeColor: "transparent"
          fillColor: look.m.alpha(look.furHi, 0.55)
          PathSvg { path: look.ell(44.5, 61, 6.5, 4.6) + " " + look.ell(55.5, 61, 6.5, 4.6) }
        }
        ShapePath {
          fillColor: "transparent"
          strokeColor: look.furLo
          strokeWidth: 2
          capStyle: ShapePath.RoundCap
          PathSvg { path: "M44,27 L46,33 M50,26 L50,33 M56,27 L54,33" }
        }
      }

      // Almond eyes with slit pupils that follow the gaze.
      Repeater {
        model: 2
        Item {
          id: eye
          required property int index
          readonly property real ex: index === 0 ? 37 : 63
          readonly property real cy: 46
          readonly property real big: look.tiny ? 1.3 : 1  // bigger eyes so they read at bar size
          readonly property real rx: (look.tiny ? 2.3 : 1.7) + 2.4 * look.dilate
          readonly property real dx: Math.max(-(7.6 - rx), Math.min(7.6 - rx, look.pupilX))
          readonly property real dy: look.pupilY
          readonly property real ry: {
            var want = 6.0 - 1.3 * look.dilate
            var room = 5.75 * (1 - Math.pow((Math.abs(dx) + rx * 0.6) / 8.5, 2)) - Math.abs(dy) - 0.3
            return Math.max(1.6, Math.min(want, room))
          }
          anchors.fill: parent
          visible: !look.off && look.phase !== "speaking"

          Item {
            anchors.fill: parent
            transform: Scale { origin.x: eye.ex; origin.y: eye.cy; xScale: eye.big; yScale: eye.big * look.eyeOpen }

            Shape {
              anchors.fill: parent
              preferredRendererType: Shape.CurveRenderer
              ShapePath {
                strokeColor: look.ink
                strokeWidth: look.tiny ? 1.8 : 1.1
                joinStyle: ShapePath.RoundJoin
                fillGradient: RadialGradient {
                  centerX: eye.ex; centerY: eye.cy + 3; centerRadius: 10
                  focalX: eye.ex; focalY: eye.cy + 3
                  GradientStop { position: 0; color: look.m.lighter(look.iris, 0.35) }
                  GradientStop { position: 0.55; color: look.iris }
                  GradientStop { position: 1; color: look.m.darker(look.iris, 0.3) }
                }
                PathSvg {
                  path: "M" + (eye.ex - 8.5) + "," + eye.cy + " Q" + eye.ex + "," + (eye.cy - 11.5) + " " + (eye.ex + 8.5) + "," + eye.cy
                      + " Q" + eye.ex + "," + (eye.cy + 11.5) + " " + (eye.ex - 8.5) + "," + eye.cy + " Z"
                }
              }
              // The pupil: a pointed slit that rounds out as it widens.
              ShapePath {
                strokeWidth: -1
                strokeColor: "transparent"
                fillColor: "#141418"
                PathSvg {
                  path: {
                    var x = eye.ex + eye.dx, y = eye.cy + eye.dy, rx = eye.rx, ry = eye.ry
                    var k = 0.12 + 0.43 * look.dilate, s = 0.55
                    return "M" + x + "," + (y - ry)
                         + " C" + (x + k * rx) + "," + (y - ry) + " " + (x + rx) + "," + (y - s * ry) + " " + (x + rx) + "," + y
                         + " C" + (x + rx) + "," + (y + s * ry) + " " + (x + k * rx) + "," + (y + ry) + " " + x + "," + (y + ry)
                         + " C" + (x - k * rx) + "," + (y + ry) + " " + (x - rx) + "," + (y + s * ry) + " " + (x - rx) + "," + y
                         + " C" + (x - rx) + "," + (y - s * ry) + " " + (x - k * rx) + "," + (y - ry) + " " + x + "," + (y - ry) + " Z"
                  }
                }
              }
            }
            Rectangle {
              visible: !look.tiny
              x: eye.ex - 2.6 - 1.4; y: 42.6 - 1.4; width: 2.8; height: 2.8; radius: 1.4
              color: "white"; opacity: 0.9
            }
            Rectangle {
              visible: !look.tiny
              x: eye.ex + 2.6 - 0.7; y: 49 - 0.7; width: 1.4; height: 1.4; radius: 0.7
              color: "white"; opacity: 0.5
            }
          }
          // The lid line that takes over as the eye closes: a content, curved-down smile.
          Shape {
            anchors.fill: parent
            opacity: Math.max(0, Math.min(1, (0.45 - look.eyeOpen) / 0.3))
            transform: Scale { origin.x: eye.ex; origin.y: eye.cy; xScale: eye.big; yScale: eye.big }
            preferredRendererType: Shape.CurveRenderer
            ShapePath {
              fillColor: "transparent"
              strokeColor: look.ink
              strokeWidth: look.tiny ? 3 : 1.8
              capStyle: ShapePath.RoundCap
              PathSvg { path: "M" + (eye.ex - 8.5) + "," + eye.cy + " Q" + eye.ex + "," + (eye.cy + 3.5) + " " + (eye.ex + 8.5) + "," + eye.cy }
            }
          }
        }
      }

      // Happy closed eyes while it talks.
      Shape {
        visible: look.phase === "speaking"
        anchors.fill: parent
        preferredRendererType: Shape.CurveRenderer
        ShapePath {
          fillColor: "transparent"
          strokeColor: look.ink
          strokeWidth: look.tiny ? 4.5 : 3
          capStyle: ShapePath.RoundCap
          PathSvg { path: "M30,48 Q37,40 44,48 M56,48 Q63,40 70,48" }
        }
      }

      // Nose and mouth.
      Shape {
        anchors.fill: parent
        preferredRendererType: Shape.CurveRenderer
        ShapePath {
          strokeWidth: -1
          strokeColor: "transparent"
          fillColor: look.pink
          PathSvg {
            path: look.tiny ? "M45,55 Q50,53.6 55,55 Q51.6,60.4 50,60.4 Q48.4,60.4 45,55 Z"
                            : "M46.6,55.6 Q50,54.6 53.4,55.6 Q51.2,59.8 50,59.8 Q48.8,59.8 46.6,55.6 Z"
          }
        }
        ShapePath {
          fillColor: look.phase === "listening" ? look.ink : "transparent"
          strokeColor: look.phase === "listening" ? "transparent" : look.ink
          strokeWidth: look.tiny || look.off || look.phase === "speaking" ? 0 : 1.8
          capStyle: ShapePath.RoundCap
          joinStyle: ShapePath.RoundJoin
          PathSvg {
            path: look.tiny || look.off || look.phase === "speaking" ? "M50,60 L50,60"
                : look.phase === "listening" ? "M45,61 Q50,67.5 55,61 Q50,62.6 45,61 Z"
                : "M44,61 Q47,64.5 50,61 Q53,64.5 56,61"
          }
        }
      }
      Rectangle {
        visible: !look.tiny && !look.off
        x: 48.2; y: 55.4; width: 2.4; height: 1.3; radius: 0.65
        color: "white"; opacity: 0.55
      }

      // Whiskers, with a twitch now and then.
      Repeater {
        model: look.tiny ? 0 : 2
        Shape {
          id: whiskers
          required property int index
          readonly property bool isRight: index === 1
          function px(x) { return isRight ? 100 - x : x }
          anchors.fill: parent
          preferredRendererType: Shape.CurveRenderer
          transform: Rotation { origin.x: whiskers.px(36); origin.y: 60.5; angle: whiskers.isRight ? -look.whisk : look.whisk }
          ShapePath {
            fillColor: "transparent"
            strokeColor: look.m.alpha(look.furHi, 0.9)
            strokeWidth: 1
            capStyle: ShapePath.RoundCap
            PathSvg {
              path: "M" + whiskers.px(36) + ",59 Q" + whiskers.px(25) + ",56.2 " + whiskers.px(14) + ",55"
                  + " M" + whiskers.px(36) + ",62 Q" + whiskers.px(25) + ",61.8 " + whiskers.px(15) + ",63.5"
            }
          }
        }
      }
    }

    // What the Cheshire cat leaves behind: faint closed eyes and the grin.
    Shape {
      visible: look.off
      anchors.fill: parent
      preferredRendererType: Shape.CurveRenderer
      ShapePath {
        fillColor: "transparent"
        strokeColor: look.m.alpha(look.m.foreground, 0.35)
        strokeWidth: look.tiny ? 4 : 2.4
        capStyle: ShapePath.RoundCap
        PathSvg { path: "M30,46 Q37,50 44,46 M56,46 Q63,50 70,46" }
      }
    }
    Shape {
      id: grin
      visible: look.off || look.phase === "speaking"
      // How far the grin is open: the lower lip follows the voice.
      readonly property real open: look.phase === "speaking" ? 0.42 + 0.58 * look.m.speakPulse : 1
      readonly property real yb: 69 + 8 * open
      function edge(x, c) { var t = (x - 33) / 34; return 60 + 2 * t * (1 - t) * (c - 60) }
      anchors.fill: parent
      opacity: look.off ? look.cheshire : 1
      preferredRendererType: Shape.CurveRenderer
      ShapePath {
        fillColor: "white"
        strokeColor: look.ink
        strokeWidth: look.tiny ? 3 : 1.6
        joinStyle: ShapePath.RoundJoin
        PathSvg { path: "M33,60 Q50," + grin.yb + " 67,60 Q50,69 33,60 Z" }
      }
      ShapePath {
        fillColor: "transparent"
        strokeColor: look.m.alpha(look.ink, look.tiny ? 0 : 0.55)
        strokeWidth: 0.9
        capStyle: ShapePath.FlatCap
        PathSvg {
          path: {
            var d = "", xs = [38.5, 44, 50, 56, 61.5]
            for (var i = 0; i < xs.length; i++)
              d += " M" + xs[i] + "," + grin.edge(xs[i], 69) + " L" + xs[i] + "," + grin.edge(xs[i], grin.yb)
            return d + " M35,61.4 Q50," + (69 + grin.yb) / 2 + " 65,61.4"
          }
        }
      }
    }
  }

  MascotBadge { m: look.m }
  MascotZzz { m: look.m }
}
