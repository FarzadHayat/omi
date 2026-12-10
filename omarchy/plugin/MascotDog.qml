import QtQuick
import QtQuick.Shapes

// Dog: the loyal fetcher. It pants happily while it waits, does the classic head tilt
// when you talk, sniffs out answers while it thinks, bounces and flops its ears as it
// fetches things, gives you puppy eyes before anything risky, and curls up to sleep
// when it is off.
MascotCanvas {
  id: look
  readonly property string phase: m.phase
  readonly property bool off: phase === "offline"
  readonly property bool tiny: m.compact
  readonly property bool live: m.animate && !m.compact
  readonly property int dur: m.animate ? 1 : 0

  readonly property color ink: "#17171b"
  readonly property color white: Qt.rgba(1, 1, 1, 1)
  // Asleep, the colours sink toward the background (solid, so overlaps stay clean).
  property real dim: off ? 0.32 : 0
  Behavior on dim { NumberAnimation { duration: 500 * look.dur; easing.type: Easing.InOutSine } }
  function sink(c) { return m.mix(c, m.solidBackground, dim) }
  readonly property color fur: sink(m.mix(m.warm, m.foreground, 0.32))
  readonly property color furHi: m.lighter(fur, 0.28)
  // Ears and eye patch: a darker brown on any theme.
  readonly property color furLo: m.light ? m.darker(fur, 0.32) : sink(m.mix(m.warm, m.solidBackground, 0.45))
  readonly property color muzzle: m.light ? m.lighter(fur, 0.62) : sink(m.mix(m.foreground, m.warm, 0.2))
  readonly property color tongue: m.mix(m.urgent, white, 0.45)

  // Head pose: springy tilt (listening, asking), lowered (asleep).
  property real tilt: phase === "listening" ? -15 : phase === "confirming" ? 9 : off ? 5 : 0
  property real drop: off ? 6 : 0
  Behavior on tilt { NumberAnimation { duration: 420 * look.dur; easing.type: Easing.OutBack; easing.overshoot: 2.2 } }
  Behavior on drop { NumberAnimation { duration: 500 * look.dur; easing.type: Easing.InOutSine } }
  property real search: 0    // thinking: the head casts about while it sniffs
  property real searchY: 0
  property real sniff: 0     // 0..1 nose twitch
  property real pant: 0.4    // 0..1 tongue in and out
  property real hop: 0       // 0..1 excited bounce
  property real flop: 0      // 0..1 ears flopping with the bounce

  // Ears: lifted when listening, flopping when acting, drooped when asleep.
  property real earLift: phase === "listening" ? 20 : off ? -8 : 0
  Behavior on earLift { NumberAnimation { duration: 320 * look.dur; easing.type: Easing.OutBack; easing.overshoot: 1.6 } }

  // Brows: [left angle, right angle, raise]. Inner ends up for puppy eyes.
  readonly property var brow: phase === "confirming" ? [-14, 14, -2.4] : phase === "listening" ? [-6, 6, -3]
                            : phase === "acting" ? [10, -10, 1] : [0, 0, 0]

  function ell(cx, cy, rx, ry) {
    return "M" + (cx - rx) + "," + cy + " A" + rx + "," + ry + " 0 1,0 " + (cx + rx) + "," + cy
         + " A" + rx + "," + ry + " 0 1,0 " + (cx - rx) + "," + cy + " Z"
  }

  SequentialAnimation on pant {
    running: look.live && (look.phase === "idle" || look.phase === "acting")
    loops: Animation.Infinite
    NumberAnimation { to: 1; duration: 380; easing.type: Easing.InOutSine }
    NumberAnimation { to: 0; duration: 380; easing.type: Easing.InOutSine }
  }
  SequentialAnimation on sniff {
    running: look.live && look.phase === "thinking"
    loops: Animation.Infinite
    onStopped: look.sniff = 0
    NumberAnimation { to: 1; duration: 110; easing.type: Easing.InOutSine }
    NumberAnimation { to: 0; duration: 110; easing.type: Easing.InOutSine }
    NumberAnimation { to: 1; duration: 110; easing.type: Easing.InOutSine }
    NumberAnimation { to: 0; duration: 110; easing.type: Easing.InOutSine }
    PauseAnimation { duration: 260 }
  }
  SequentialAnimation {
    running: look.live && look.phase === "thinking"
    loops: Animation.Infinite
    onStopped: { look.search = 0; look.searchY = 0 }
    ParallelAnimation {
      NumberAnimation { target: look; property: "search"; to: -6; duration: 960; easing.type: Easing.InOutSine }
      NumberAnimation { target: look; property: "searchY"; to: 2; duration: 960; easing.type: Easing.InOutSine }
    }
    NumberAnimation { target: look; property: "search"; to: 5; duration: 720; easing.type: Easing.InOutSine }
    ParallelAnimation {
      NumberAnimation { target: look; property: "search"; to: 0; duration: 720; easing.type: Easing.InOutSine }
      NumberAnimation { target: look; property: "searchY"; to: 0; duration: 720; easing.type: Easing.InOutSine }
    }
  }
  SequentialAnimation {
    running: look.live && look.phase === "acting"
    loops: Animation.Infinite
    onStopped: { look.hop = 0; look.flop = 0 }
    ParallelAnimation {
      NumberAnimation { target: look; property: "hop"; to: 1; duration: 400; easing.type: Easing.InOutSine }
      SequentialAnimation {
        NumberAnimation { target: look; property: "flop"; to: 1; duration: 200; easing.type: Easing.InOutSine }
        NumberAnimation { target: look; property: "flop"; to: 0; duration: 200; easing.type: Easing.InOutSine }
      }
    }
    ParallelAnimation {
      NumberAnimation { target: look; property: "hop"; to: 0; duration: 400; easing.type: Easing.InOutSine }
      SequentialAnimation {
        NumberAnimation { target: look; property: "flop"; to: 1; duration: 200; easing.type: Easing.InOutSine }
        NumberAnimation { target: look; property: "flop"; to: 0; duration: 200; easing.type: Easing.InOutSine }
      }
    }
  }

  // Shadow on the floor: smaller while it bounces up.
  MascotSoft {
    visible: !look.tiny
    cx: 50; cy: 94; rx: 25 - look.hop * 4; ry: 3.4
    color: "black"
    strength: 0.3 - look.hop * 0.1
  }

  Item {
    id: dog
    width: 100; height: 100
    y: (look.phase === "listening" || look.phase === "thinking" || look.phase === "speaking" ? -3.5 * look.m.bob : 0) - 5 * look.hop
    readonly property real breathe: look.phase === "idle" || look.off ? 1 + 0.018 * look.m.breath : 1
    transform: Scale { origin.x: 50; origin.y: 50; xScale: dog.breathe; yScale: dog.breathe }

    Item {
      id: head
      anchors.fill: parent
      transform: [
        Rotation { origin.x: 50; origin.y: 72; angle: look.tilt + look.search },
        Translate { y: look.drop + look.searchY }
      ]

      // Collar and tag.
      Shape {
        visible: !look.tiny
        anchors.fill: parent
        preferredRendererType: Shape.CurveRenderer
        ShapePath {
          fillColor: "transparent"
          strokeColor: look.m.accent
          strokeWidth: 5
          capStyle: ShapePath.RoundCap
          PathSvg { path: "M30,74 Q50,86 70,74" }
        }
        ShapePath {
          fillColor: "transparent"
          strokeColor: look.m.alpha(look.m.lighter(look.m.accent, 0.5), 0.7)
          strokeWidth: 1.1
          capStyle: ShapePath.RoundCap
          PathSvg { path: "M33,74.2 Q50,83.2 67,74.2" }
        }
        ShapePath {
          strokeColor: look.furLo
          strokeWidth: 1
          fillGradient: RadialGradient {
            centerX: 48.6; centerY: 81.6; centerRadius: 5.5
            focalX: 48.6; focalY: 81.6
            GradientStop { position: 0; color: look.m.lighter(look.m.warm, 0.45) }
            GradientStop { position: 1; color: look.m.warm }
          }
          PathSvg { path: look.ell(50, 83, 4, 4) }
        }
      }

      // Head, lit from the top left.
      Shape {
        anchors.fill: parent
        preferredRendererType: Shape.CurveRenderer
        ShapePath {
          strokeWidth: -1
          strokeColor: "transparent"
          fillGradient: RadialGradient {
            centerX: 42; centerY: 36; centerRadius: 42
            focalX: 42; focalY: 36
            GradientStop { position: 0; color: look.furHi }
            GradientStop { position: 0.72; color: look.fur }
            GradientStop { position: 1; color: look.m.mix(look.fur, look.furLo, 0.3) }
          }
          PathSvg { path: look.tiny ? look.ell(50, 48, 30, 28) : look.ell(50, 48, 27, 26) }
        }
      }

      // Floppy ears.
      Repeater {
        model: 2
        Shape {
          id: ear
          required property int index
          readonly property bool isRight: index === 1
          readonly property real angle: look.earLift + look.flop * 30
          function px(x) { return isRight ? 100 - x : x }
          anchors.fill: parent
          preferredRendererType: Shape.CurveRenderer
          transform: Rotation { origin.x: ear.px(30); origin.y: 30; angle: ear.isRight ? -ear.angle : ear.angle }
          ShapePath {
            strokeWidth: -1
            strokeColor: "transparent"
            fillGradient: LinearGradient {
              x1: 0; y1: 28; x2: 0; y2: 70
              GradientStop { position: 0; color: look.furLo }
              GradientStop { position: 1; color: look.m.darker(look.furLo, 0.18) }
            }
            PathSvg {
              path: "M" + ear.px(30) + ",28 C" + ear.px(14) + ",28 " + ear.px(8) + ",52 " + ear.px(14) + ",66"
                  + " C" + ear.px(18) + ",72 " + ear.px(26) + ",64 " + ear.px(29) + ",52 Z"
            }
          }
        }
      }

      // Eye patch, muzzle and brows.
      Shape {
        anchors.fill: parent
        preferredRendererType: Shape.CurveRenderer
        ShapePath {
          strokeWidth: -1
          strokeColor: "transparent"
          fillColor: look.m.alpha(look.furLo, look.tiny ? 0 : 0.55)
          PathSvg { path: look.ell(58, 38, 10, 9) }
        }
        ShapePath {
          strokeWidth: -1
          strokeColor: "transparent"
          fillGradient: LinearGradient {
            x1: 0; y1: 49; x2: 0; y2: 72
            GradientStop { position: 0; color: look.m.lighter(look.muzzle, 0.2) }
            GradientStop { position: 1; color: look.muzzle }
          }
          PathSvg { path: look.tiny ? look.ell(50, 60, 16, 12) : look.ell(50, 60, 14, 10.5) }
        }
      }
      Repeater {
        model: look.tiny ? 0 : 2
        Rectangle {
          required property int index
          x: (index === 0 ? 38 : 62) - 3.6
          y: 35 + look.brow[2] - 2.2
          width: 7.2; height: 4.4; radius: 2.2
          rotation: look.brow[index]
          color: look.furLo
          antialiasing: true
          Behavior on y { NumberAnimation { duration: 260 * look.dur; easing.type: Easing.OutBack } }
          Behavior on rotation { NumberAnimation { duration: 260 * look.dur; easing.type: Easing.OutBack } }
        }
      }

      // Big round puppy eyes when it asks; otherwise the shared eye shapes.
      MascotEyes {
        m: look.m
        phase: look.phase === "confirming" ? "listening" : look.phase
        leftX: 38; rightX: 62; cy: 44
        w: look.tiny ? 10 : look.phase === "confirming" ? 9 : 7.5
        h: look.tiny ? 11 : look.phase === "confirming" ? 10.5 : 8.5
        color: look.ink
        glow: false
        Behavior on w { NumberAnimation { duration: 220 * look.dur; easing.type: Easing.OutCubic } }
        Behavior on h { NumberAnimation { duration: 220 * look.dur; easing.type: Easing.OutCubic } }
        // A second, lower catchlight makes the puppy eyes glisten.
        Repeater {
          model: look.phase === "confirming" && !look.tiny ? 2 : 0
          Rectangle {
            required property int index
            width: 1.8; height: 1.8; radius: 0.9
            x: (index === 0 ? 38 : 62) + 2.2 - 0.9
            y: 44 + 3.2 - 0.9
            color: "white"; opacity: 0.7
          }
        }
      }

      // Nose: sniffs while it thinks.
      Item {
        anchors.fill: parent
        transform: Scale { origin.x: 50; origin.y: 54; xScale: 1 + 0.12 * look.sniff; yScale: 1 + 0.12 * look.sniff }
        Shape {
          anchors.fill: parent
          y: -0.6 * look.sniff
          preferredRendererType: Shape.CurveRenderer
          ShapePath {
            strokeWidth: -1
            strokeColor: "transparent"
            fillColor: look.ink
            PathSvg {
              path: look.tiny ? "M42.5,51.5 Q50,47.5 57.5,51.5 Q57.5,58.5 50,59.6 Q42.5,58.5 42.5,51.5 Z"
                              : "M44,52 Q50,48.5 56,52 Q56,57.5 50,58.5 Q44,57.5 44,52 Z"
            }
          }
          Rectangle {
            visible: !look.tiny
            x: 47.4 - 1.7; y: 51.6 - 0.9; width: 3.4; height: 1.8; radius: 0.9
            rotation: -12
            color: "white"; opacity: 0.55
          }
        }
      }

      // Mouth: panting tongue (idle, acting), open and talking (speaking), closed otherwise.
      Item {
        visible: !look.tiny
        anchors.fill: parent
        readonly property bool panting: look.phase === "idle" || look.phase === "acting"
        readonly property bool talking: look.phase === "speaking"

        Shape {
          visible: parent.panting
          anchors.fill: parent
          preferredRendererType: Shape.CurveRenderer
          transform: Scale { origin.x: 50; origin.y: 63.5; yScale: 0.75 + 0.35 * look.pant }
          ShapePath {
            strokeWidth: -1
            strokeColor: "transparent"
            fillGradient: LinearGradient {
              x1: 0; y1: 63.5; x2: 0; y2: 73
              GradientStop { position: 0; color: look.m.darker(look.tongue, 0.12) }
              GradientStop { position: 1; color: look.tongue }
            }
            PathSvg { path: "M46,63.5 Q46,73 50,73 Q54,73 54,63.5 Z" }
          }
          ShapePath {
            fillColor: "transparent"
            strokeColor: look.m.darker(look.tongue, 0.25)
            strokeWidth: 0.8
            capStyle: ShapePath.RoundCap
            PathSvg { path: "M50,64.5 L50,69" }
          }
        }

        Shape {
          id: talk
          visible: parent.talking
          anchors.fill: parent
          preferredRendererType: Shape.CurveRenderer
          readonly property real ry: 2 + 3.6 * look.m.speakPulse
          readonly property real cy: 60.6 + ry
          ShapePath {
            strokeWidth: -1
            strokeColor: "transparent"
            fillColor: look.ink
            PathSvg { path: look.ell(50, talk.cy, 6, talk.ry) }
          }
          ShapePath {
            strokeWidth: -1
            strokeColor: "transparent"
            fillColor: look.tongue
            PathSvg { path: look.ell(50, talk.cy + talk.ry * 0.55, 3.8, talk.ry * 0.45) }
          }
        }

        Shape {
          anchors.fill: parent
          preferredRendererType: Shape.CurveRenderer
          ShapePath {
            fillColor: "transparent"
            strokeColor: look.ink
            strokeWidth: 1.8
            capStyle: ShapePath.RoundCap
            joinStyle: ShapePath.RoundJoin
            PathSvg {
              path: look.phase === "speaking" ? "M50,58 L50,60.6"
                  : "M50,58 L50,62 M50,62 Q45,66 41.5,62.5 M50,62 Q55,66 58.5,62.5"
            }
          }
        }
      }
    }
  }

  MascotBadge { m: look.m }
  MascotZzz { m: look.m }
}
