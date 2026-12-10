import QtQuick
import QtQuick.Shapes

// Sticky: the eager desktop helper, a sticky note with very expressive eyebrows. It
// hops to get your attention, scribbles notes while it thinks, shakes with excitement
// while it works, and folds over, dim and drooping, when it is off.
MascotCanvas {
  id: look
  readonly property string phase: m.phase
  readonly property bool off: phase === "offline"
  readonly property bool live: m.animate && !m.compact

  // Paper takes the theme's yellow; off, it fades toward the background.
  property color paper: off ? m.mix(m.warm, m.solidBackground, 0.62) : m.warm
  Behavior on paper { ColorAnimation { duration: look.m.animate ? 450 : 0; easing.type: Easing.InOutSine } }
  readonly property color paperHi: m.lighter(paper, 0.28)
  readonly property color paperLo: m.darker(paper, 0.22)
  // Ink stays legible on any paper: near-black on bright paper, pale on dim paper.
  readonly property color ink: m.luminance(paper) > 0.32 ? m.darker(paper, 0.84) : m.lighter(paper, 0.6)

  // Eyebrows per phase: [left angle, right angle, left lift, right lift].
  readonly property var brows: ({
    idle: [0, 0, 0, 0], listening: [-8, 8, -5, -5], thinking: [0, 12, -6, 1], speaking: [-5, 5, -3, -3],
    acting: [16, -16, 2, 2], confirming: [4, -14, 0, -7], offline: [0, 0, 3, 3]
  })[phase] || [0, 0, 0, 0]
  property real browLA: brows[0]
  property real browRA: brows[1]
  property real browLY: brows[2]
  property real browRY: brows[3]
  Behavior on browLA { NumberAnimation { duration: look.m.animate ? 260 : 0; easing.type: Easing.OutBack; easing.overshoot: 2 } }
  Behavior on browRA { NumberAnimation { duration: look.m.animate ? 260 : 0; easing.type: Easing.OutBack; easing.overshoot: 2 } }
  Behavior on browLY { NumberAnimation { duration: look.m.animate ? 260 : 0; easing.type: Easing.OutBack; easing.overshoot: 2 } }
  Behavior on browRY { NumberAnimation { duration: look.m.animate ? 260 : 0; easing.type: Easing.OutBack; easing.overshoot: 2 } }

  property real hopY: 0
  property real hopRot: 0
  property real shake: 0
  property real browBob: 0
  property real scribble: 0  // 0..1 loop of the thinking scribbles
  readonly property real scribbleA: live ? scribble : 0.7
  readonly property real scribbleB: live ? (scribble + 0.6875) % 1 : 0.7
  property real droop: off ? 1 : 0
  Behavior on droop { NumberAnimation { duration: look.m.animate ? 600 : 0; easing.type: Easing.OutBack; easing.overshoot: 1.3 } }

  SequentialAnimation {
    running: look.live && look.phase === "idle"
    loops: Animation.Infinite
    onStopped: { look.hopY = 0; look.hopRot = 0 }
    PauseAnimation { duration: 4200 }
    ParallelAnimation {
      NumberAnimation { target: look; property: "hopY"; to: -6; duration: 240; easing.type: Easing.OutQuad }
      NumberAnimation { target: look; property: "hopRot"; to: -3; duration: 240; easing.type: Easing.OutQuad }
    }
    ParallelAnimation {
      NumberAnimation { target: look; property: "hopY"; to: 0; duration: 220; easing.type: Easing.InQuad }
      NumberAnimation { target: look; property: "hopRot"; to: 1; duration: 220; easing.type: Easing.InOutSine }
    }
    NumberAnimation { target: look; property: "hopRot"; to: 0; duration: 320; easing.type: Easing.OutBack }
  }
  SequentialAnimation on shake {
    running: look.live && look.phase === "acting"
    loops: Animation.Infinite
    onStopped: look.shake = 0
    NumberAnimation { from: -3; to: 3; duration: 280; easing.type: Easing.InOutSine }
    NumberAnimation { from: 3; to: -3; duration: 280; easing.type: Easing.InOutSine }
  }
  SequentialAnimation on browBob {
    running: look.live && look.phase === "speaking"
    loops: Animation.Infinite
    onStopped: look.browBob = 0
    NumberAnimation { to: -2.5; duration: 320; easing.type: Easing.InOutSine }
    NumberAnimation { to: 0; duration: 320; easing.type: Easing.InOutSine }
  }
  NumberAnimation on scribble {
    running: look.live && look.phase === "thinking"
    from: 0; to: 1
    duration: 1600
    loops: Animation.Infinite
  }

  Item {
    id: floater
    width: 100; height: 100
    y: -3.5 * look.m.bob + look.hopY + 4 * look.droop
    transformOrigin: Item.Center
    rotation: look.hopRot + look.shake + 5 * look.droop

    Item {
      id: note
      width: 100; height: 100
      rotation: -3
      transformOrigin: Item.Center

      // Soft drop shadow, a few stacked edges instead of a blur. It spreads as the note hops.
      Shape {
        visible: !look.m.compact
        anchors.fill: parent
        preferredRendererType: Shape.CurveRenderer
        opacity: 1 + look.hopY * 0.06
        transform: Translate { x: -look.hopY * 0.25; y: -look.hopY * 0.5 }
        ShapePath {
          fillColor: "transparent"
          strokeColor: Qt.rgba(0, 0, 0, 0.06)
          strokeWidth: 7
          joinStyle: ShapePath.RoundJoin
          PathSvg { path: "M16,18 H88 V74 L74,90 H16 Z" }
        }
        ShapePath {
          fillColor: Qt.rgba(0, 0, 0, 0.16)
          strokeColor: Qt.rgba(0, 0, 0, 0.08)
          strokeWidth: 3.5
          joinStyle: ShapePath.RoundJoin
          PathSvg { path: "M16,18 H88 V74 L74,90 H16 Z" }
        }
      }

      Shape {
        anchors.fill: parent
        preferredRendererType: Shape.CurveRenderer
        // Paper.
        ShapePath {
          strokeWidth: -1
          strokeColor: "transparent"
          fillGradient: LinearGradient {
            x1: 13; y1: 13; x2: 35; y2: 87
            GradientStop { position: 0; color: look.paperHi }
            GradientStop { position: 0.55; color: look.paper }
            GradientStop { position: 1; color: look.m.mix(look.paper, look.paperLo, 0.35) }
          }
          PathSvg { path: "M13,13 H87 V71 L71,87 H13 Z" }
        }
        // Glue strip along the top.
        ShapePath {
          strokeWidth: -1
          strokeColor: "transparent"
          fillGradient: LinearGradient {
            x1: 0; y1: 13; x2: 0; y2: 24
            GradientStop { position: 0; color: look.m.alpha(look.paperLo, look.m.compact ? 0 : 0.3) }
            GradientStop { position: 0.8; color: look.m.alpha(look.paperLo, look.m.compact ? 0 : 0.2) }
            GradientStop { position: 1; color: look.m.alpha(look.paperLo, 0) }
          }
          PathSvg { path: "M13,13 H87 V24 H13 Z" }
        }
        // Shadow under the curled corner.
        ShapePath {
          strokeWidth: -1
          strokeColor: "transparent"
          fillColor: look.m.alpha(look.paperLo, look.m.compact ? 0 : 0.4)
          PathSvg { path: "M87,71 L71,87 Q73.5,76.5 87,71 Z" }
        }
        // The curl itself, catching light toward its tip.
        ShapePath {
          strokeWidth: -1
          strokeColor: "transparent"
          fillGradient: LinearGradient {
            x1: 79; y1: 79; x2: 74; y2: 74
            GradientStop { position: 0; color: look.m.mix(look.paper, look.paperHi, 0.3) }
            GradientStop { position: 1; color: look.m.lighter(look.paperHi, 0.2) }
          }
          PathSvg { path: "M87,71 L71,87 Q72,74 87,71 Z" }
        }
      }

      // Eyebrows: the signature. Each is a little arc that tilts and lifts per phase.
      Item {
        width: 100; height: 100
        y: look.browBob
        Repeater {
          model: 2
          Shape {
            required property int index
            readonly property real bx: index === 0 ? 37 : 63
            width: 100; height: 100
            y: (index === 0 ? look.browLY : look.browRY) + (look.m.compact ? -3 : 0)
            preferredRendererType: Shape.CurveRenderer
            transform: Rotation { origin.x: bx; origin.y: 33; angle: index === 0 ? look.browLA : look.browRA }
            ShapePath {
              fillColor: "transparent"
              strokeColor: look.ink
              strokeWidth: look.m.compact ? 6.5 : 3.4
              capStyle: ShapePath.RoundCap
              PathSvg { path: "M" + (bx - 7) + ",35 Q" + bx + ",30 " + (bx + 7) + ",35" }
            }
          }
        }
      }

      MascotEyes {
        m: look.m
        leftX: 37; rightX: 63; cy: look.m.compact ? 50 : 45
        w: look.m.compact ? 10 : 7
        h: look.m.compact ? 15 : 11
        color: look.ink
        glow: false
      }

      // Mouths, one per phase, crossfading.
      Item {
        visible: !look.m.compact
        width: 100; height: 100

        Shape {
          anchors.fill: parent
          preferredRendererType: Shape.CurveRenderer
          // Strokes: idle smile, acting tight smile, offline sleepy line, thinking flat line.
          ShapePath {
            fillColor: "transparent"
            strokeColor: look.m.alpha(look.ink, look.mouthIs("idle"))
            strokeWidth: 3
            capStyle: ShapePath.RoundCap
            PathSvg { path: "M43,58 Q50,64 57,58" }
          }
          ShapePath {
            fillColor: "transparent"
            strokeColor: look.m.alpha(look.ink, look.mouthIs("acting"))
            strokeWidth: 3
            capStyle: ShapePath.RoundCap
            PathSvg { path: "M44,59 Q50,62 56,59" }
          }
          ShapePath {
            fillColor: "transparent"
            strokeColor: look.m.alpha(look.ink, look.mouthIs("offline"))
            strokeWidth: 2.5
            capStyle: ShapePath.RoundCap
            PathSvg { path: "M45,60 Q50,58 55,60" }
          }
          ShapePath {
            fillColor: "transparent"
            strokeColor: look.m.alpha(look.ink, look.mouthIs("thinking"))
            strokeWidth: 3
            capStyle: ShapePath.RoundCap
            PathSvg { path: "M46,58 L54,57" }
          }
          // Listening: an open, eager D.
          ShapePath {
            strokeWidth: -1
            strokeColor: "transparent"
            fillColor: look.m.alpha(look.ink, look.mouthIs("listening"))
            PathSvg { path: "M42,56 Q50,68 58,56 Z" }
          }
          ShapePath {
            strokeWidth: -1
            strokeColor: "transparent"
            fillColor: look.m.alpha(look.m.mix(look.ink, look.m.urgent, 0.55), look.mouthIs("listening"))
            PathSvg { path: "M46,60.6 Q50,58.6 54,60.6 Q50,63.4 46,60.6 Z" }
          }
          // Thinking: two lines of notes being scribbled, over and over.
          ShapePath {
            fillColor: "transparent"
            strokeColor: look.m.alpha(look.ink, 0.55 * look.mouthIs("thinking") * look.scribbleFade(look.scribbleA))
            strokeWidth: 2
            capStyle: ShapePath.RoundCap
            joinStyle: ShapePath.RoundJoin
            PathSvg { path: look.scribblePath(70, 5, look.scribbleA) }
          }
          ShapePath {
            fillColor: "transparent"
            strokeColor: look.m.alpha(look.ink, 0.55 * look.mouthIs("thinking") * look.scribbleFade(look.scribbleB))
            strokeWidth: 2
            capStyle: ShapePath.RoundCap
            joinStyle: ShapePath.RoundJoin
            PathSvg { path: look.scribblePath(78, 3, look.scribbleB) }
          }
        }

        // Speaking: a talking oval. Confirming: a small "o".
        Rectangle {
          readonly property real ry: 4.5 * (0.3 + 0.8 * look.m.speakPulse)
          x: 45; y: 59 - ry; width: 10; height: ry * 2; radius: Math.min(5, ry)
          color: look.ink
          opacity: look.mouthIs("speaking")
          visible: opacity > 0
        }
        Rectangle {
          x: 47; y: 56.5; width: 6; height: 7; radius: 3
          color: look.ink
          opacity: look.mouthIs("confirming")
          visible: opacity > 0
        }
      }
    }
  }

  MascotBadge { m: look.m }
  MascotZzz { m: look.m }

  // Mouth crossfade: each mouth's opacity eases toward 1 for its own phase.
  property string mouth: phase
  property real mouthIn: 1
  onPhaseChanged: { mouthIn = 0; mouth = phase; mouthFade.restart() }
  NumberAnimation { id: mouthFade; target: look; property: "mouthIn"; to: 1; duration: look.m.animate ? 180 : 0; easing.type: Easing.OutCubic }
  function mouthIs(p) { return mouth === p ? mouthIn : 0 }

  // A wavy line of humps from x = 26, drawn up to `t` of the way (the reveal takes the
  // first 60% of the loop, like a pen moving left to right).
  function scribblePath(y, humps, t) {
    var reveal = Math.min(1, t / 0.6)
    reveal = reveal < 0.5 ? 2 * reveal * reveal : 1 - Math.pow(-2 * reveal + 2, 2) / 2
    var drawn = reveal * humps
    var d = "M26," + y
    for (var i = 0; i < humps && i < drawn; i++) {
      var f = Math.min(1, drawn - i)
      var x0 = 26 + 8 * i, cx = x0 + 4, cy = y + (i % 2 === 0 ? -5 : 5), x1 = x0 + 8
      var ax = x0 + (cx - x0) * f, ay = y + (cy - y) * f
      var bx = cx + (x1 - cx) * f, by = cy + (y - cy) * f
      d += " Q" + ax + "," + ay + " " + (ax + (bx - ax) * f) + "," + (ay + (by - ay) * f)
    }
    return d
  }
  // The scribble fades out just before the loop starts the line over.
  function scribbleFade(t) { return t > 0.88 ? (1 - t) / 0.12 : 1 }
}
