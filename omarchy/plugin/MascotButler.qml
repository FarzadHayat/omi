import QtQuick
import QtQuick.Shapes

// Butler: a gentleman with a top hat, a gold monocle on a fine chain, a curly
// mustache and a bow tie. He tips his hat now and then, lifts it to listen,
// bows as he sets to work, and pulls it over his eyes to sleep.
MascotCanvas {
  id: look
  readonly property string phase: m.phase
  readonly property bool off: phase === "offline"
  readonly property color fg: m.foreground
  readonly property color gold: m.warm
  // A top hat reads as a dark silhouette: charcoal over a dark theme, deep ink over a light one.
  readonly property color hat: m.light ? m.darker(m.foreground, 0.2) : m.mix(m.solidBackground, m.foreground, 0.2)
  readonly property color hatHi: m.light ? m.mix(m.foreground, m.solidBackground, 0.22) : m.mix(m.solidBackground, m.foreground, 0.36)
  readonly property color hatLo: m.darker(hat, 0.35)
  readonly property color hatEdge: m.light ? m.darker(m.foreground, 0.45) : m.mix(m.solidBackground, m.foreground, m.compact ? 0.8 : 0.62)

  property real tip: 0       // 0..1 idle hat tip
  property real twitch: 0    // mustache twitch, degrees
  property real bow: 0       // 0..1 acting bow (and hat doff)
  property real glint: 0     // 0..1 sweep across the monocle lens
  property real lift: phase === "listening" ? 1 : 0
  property real down: off ? 1 : 0
  property real raise: phase === "confirming" ? 1 : 0
  property real faceShown: off ? 0 : 1
  Behavior on lift { NumberAnimation { duration: look.m.animate ? 300 : 0; easing.type: Easing.OutBack; easing.overshoot: 1.6 } }
  Behavior on down { NumberAnimation { duration: look.m.animate ? 520 : 0; easing.type: Easing.InOutCubic } }
  Behavior on raise { NumberAnimation { duration: look.m.animate ? 260 : 0; easing.type: Easing.OutBack } }
  Behavior on faceShown { NumberAnimation { duration: look.m.animate ? 320 : 0; easing.type: Easing.InOutSine } }

  readonly property bool live: m.animate && !m.compact
  readonly property real talk: phase === "speaking" ? Math.max(0, (m.speakPulse - 0.25) / 0.75) : 0

  SequentialAnimation on tip {
    running: look.live && look.phase === "idle"
    loops: Animation.Infinite
    onStopped: look.tip = 0
    PauseAnimation { duration: 4900 }
    NumberAnimation { to: 1; duration: 360; easing.type: Easing.OutBack; easing.overshoot: 1.4 }
    PauseAnimation { duration: 260 }
    NumberAnimation { to: 0; duration: 480; easing.type: Easing.InOutCubic }
  }
  SequentialAnimation on twitch {
    running: look.live && (look.phase === "idle" || look.phase === "thinking")
    loops: Animation.Infinite
    onStopped: look.twitch = 0
    PauseAnimation { duration: look.phase === "thinking" ? 1500 : 3170 }
    NumberAnimation { to: -5; duration: 100; easing.type: Easing.OutCubic }
    NumberAnimation { to: 4; duration: 120; easing.type: Easing.InOutSine }
    NumberAnimation { to: -1.5; duration: 110; easing.type: Easing.InOutSine }
    NumberAnimation { to: 0; duration: 150; easing.type: Easing.OutCubic }
  }
  SequentialAnimation on bow {
    running: look.live && look.phase === "acting"
    loops: Animation.Infinite
    onStopped: look.bow = 0
    PauseAnimation { duration: 240 }
    NumberAnimation { to: 1; duration: 400; easing.type: Easing.InOutCubic }
    PauseAnimation { duration: 350 }
    NumberAnimation { to: 0; duration: 370; easing.type: Easing.InOutCubic }
    PauseAnimation { duration: 240 }
  }
  SequentialAnimation on glint {
    running: look.live && !look.off
    loops: Animation.Infinite
    onStopped: look.glint = 0
    PauseAnimation { duration: look.phase === "thinking" ? 1500 : 3800 }
    NumberAnimation { from: 0; to: 1; duration: 520; easing.type: Easing.InOutSine }
    PauseAnimation { duration: 380 }
  }

  Item {
    id: floater
    width: 100; height: 100
    y: -3.5 * look.m.bob
    transformOrigin: Item.Center
    scale: 1 + 0.018 * (look.phase === "idle" || look.off ? look.m.breath : 0)

    Item {
      id: whole
      width: 100; height: 100
      transform: [
        Rotation { origin.x: 50; origin.y: 92; angle: 9 * look.bow },
        Translate { y: 4 * look.bow }
      ]

      // The solid silhouette extends from under the hat to behind the bow tie.
      Shape {
        id: head
        readonly property color solidForeground: look.m.alpha(look.fg, 1)
        anchors.fill: parent
        preferredRendererType: Shape.CurveRenderer
        ShapePath {
          strokeColor: look.m.mix(look.m.solidBackground, head.solidForeground, look.m.compact ? 0.55 : look.m.light ? 0.22 : 0.26)
          strokeWidth: look.m.compact ? 4 : 1
          fillGradient: RadialGradient {
            centerX: 44; centerY: 42; centerRadius: 34
            focalX: centerX; focalY: centerY
            GradientStop { position: 0; color: look.m.mix(look.m.solidBackground, head.solidForeground, look.m.light ? 0.05 : 0.17) }
            GradientStop { position: 1; color: look.m.mix(look.m.solidBackground, head.solidForeground, look.m.light ? 0.12 : 0.08) }
          }
          PathSvg { path: look.ellipse(50, 52, 30, 34) }
        }
      }

      MascotEyes {
        m: look.m
        leftX: 38; rightX: 62; cy: 44
        w: look.m.compact ? 10 : 6
        h: look.m.compact ? 14 : 9
        color: look.fg
        glow: false
        catchlight: false
        opacity: look.faceShown
        visible: opacity > 0
      }

      // Monocle: a gold rim with a glass lens, a glint that sweeps across it and a fine
      // beaded chain. Raised with the eyebrow while Omi waits on a question.
      Item {
        id: monocle
        readonly property real cx: 62
        readonly property real cy: 44 - 3 * look.raise
        readonly property real r: 10.5
        visible: !look.m.compact && opacity > 0
        opacity: look.faceShown
        width: 100; height: 100

        Shape {
          anchors.fill: parent
          preferredRendererType: Shape.CurveRenderer
          // Chain from the rim down to a waistcoat that isn't there.
          ShapePath {
            fillColor: "transparent"
            strokeColor: look.m.alpha(look.gold, 0.85)
            strokeWidth: 1.2
            capStyle: ShapePath.RoundCap
            strokeStyle: ShapePath.DashLine
            dashPattern: [0.05, 1.7]
            PathSvg {
              path: "M" + (monocle.cx + 7.6) + "," + (monocle.cy + 7.4)
                    + " Q" + (82 + look.m.breath * 1.2) + "," + (62 - 1.5 * look.raise) + " 76,78"
            }
          }
          // Lens.
          ShapePath {
            strokeWidth: -1
            strokeColor: "transparent"
            fillGradient: RadialGradient {
              centerX: monocle.cx - 3; centerY: monocle.cy - 4; centerRadius: monocle.r * 1.3
              focalX: centerX; focalY: centerY
              GradientStop { position: 0; color: look.m.alpha(look.fg, 0.13) }
              GradientStop { position: 1; color: look.m.alpha(look.fg, 0.04) }
            }
            PathSvg { path: look.circle(monocle.cx, monocle.cy, monocle.r - 1) }
          }
          // Glint: a bright streak, clipped to the lens by working out its chord.
          ShapePath {
            fillColor: "transparent"
            strokeColor: Qt.rgba(1, 1, 1, 0.9 * Math.sin(Math.PI * look.glint))
            strokeWidth: 2.4
            capStyle: ShapePath.RoundCap
            PathSvg { path: look.glintPath(monocle.cx, monocle.cy, monocle.r - 2.4, -6 + 12 * look.glint) }
          }
          // Gold rim, lit from the top left.
          ShapePath {
            strokeWidth: -1
            strokeColor: "transparent"
            fillRule: ShapePath.OddEvenFill
            fillGradient: LinearGradient {
              x1: monocle.cx - 8; y1: monocle.cy - 9; x2: monocle.cx + 8; y2: monocle.cy + 9
              GradientStop { position: 0; color: look.m.lighter(look.gold, 0.5) }
              GradientStop { position: 0.45; color: look.gold }
              GradientStop { position: 1; color: look.m.darker(look.gold, 0.35) }
            }
            PathSvg { path: look.circle(monocle.cx, monocle.cy, monocle.r + 1.25) + " " + look.circle(monocle.cx, monocle.cy, monocle.r - 1.25) }
          }
        }
        // Little ring where the chain hooks on.
        Rectangle {
          x: monocle.cx + 7.6 - 1.6; y: monocle.cy + 7.4 - 1.6
          width: 3.2; height: 3.2; radius: 1.6
          color: "transparent"
          border.width: 0.9
          border.color: look.m.darker(look.gold, 0.15)
        }
      }

      // Curly mustache. Twitches while idle or thinking, bounces along while speaking.
      Shape {
        id: stache
        anchors.fill: parent
        preferredRendererType: Shape.CurveRenderer
        transform: [
          Rotation { origin.x: 50; origin.y: 53; angle: look.twitch },
          Scale { origin.x: 50; origin.y: 53; xScale: (look.m.compact ? 1.2 : 1) * (1 + 0.05 * look.talk); yScale: look.m.compact ? 1.35 : 1 },
          Translate { y: 2.2 * look.talk + (look.m.compact ? -2 : 0) }
        ]
        ShapePath {
          strokeWidth: -1
          strokeColor: "transparent"
          fillGradient: LinearGradient {
            x1: 0; y1: 53; x2: 0; y2: 66
            GradientStop { position: 0; color: look.m.lighter(look.fg, 0.12) }
            GradientStop { position: 1; color: look.m.mix(look.fg, look.m.solidBackground, 0.22) }
          }
          PathSvg {
            path: "M50,58 C53,54 59,53 63,56 C66,59 70,59 72,55 C73,62 67,66 61,63 C57,61 53,61 50,62 Z"
                  + " M50,58 C47,54 41,53 37,56 C34,59 30,59 28,55 C27,62 33,66 39,63 C43,61 47,61 50,62 Z"
          }
        }
        // Combed highlight along the top of each side.
        ShapePath {
          fillColor: "transparent"
          strokeColor: Qt.rgba(1, 1, 1, look.m.compact ? 0 : 0.3)
          strokeWidth: 0.9
          capStyle: ShapePath.RoundCap
          PathSvg { path: "M53,57 C56,55.5 59.5,55.5 62.5,57.5 M47,57 C44,55.5 40.5,55.5 37.5,57.5" }
        }
      }

      // Bow tie.
      Shape {
        visible: !look.m.compact
        anchors.fill: parent
        preferredRendererType: Shape.CurveRenderer
        ShapePath {
          strokeWidth: -1
          strokeColor: "transparent"
          fillGradient: LinearGradient {
            x1: 36; y1: 0; x2: 64; y2: 0
            GradientStop { position: 0; color: look.m.lighter(look.m.accent, 0.12) }
            GradientStop { position: 0.4; color: look.m.darker(look.m.accent, 0.2) }
            GradientStop { position: 0.6; color: look.m.darker(look.m.accent, 0.2) }
            GradientStop { position: 1; color: look.m.accent }
          }
          PathSvg { path: "M50,82 L37,75.2 Q33.6,82 37,88.8 Z M50,82 L63,75.2 Q66.4,82 63,88.8 Z" }
        }
        ShapePath {
          fillColor: "transparent"
          strokeColor: look.m.alpha(look.m.darker(look.m.accent, 0.45), 0.5)
          strokeWidth: 0.8
          capStyle: ShapePath.RoundCap
          PathSvg { path: "M46,81 L39.5,78.6 M46,83 L39.5,85.4 M54,81 L60.5,78.6 M54,83 L60.5,85.4" }
        }
      }
      Rectangle {
        visible: !look.m.compact
        x: 46.5; y: 78.5; width: 7; height: 7; radius: 2
        gradient: Gradient {
          GradientStop { position: 0; color: look.m.darker(look.m.accent, 0.15) }
          GradientStop { position: 1; color: look.m.darker(look.m.accent, 0.42) }
        }
      }

      // Top hat. Tips now and then, lifts to listen, doffs with the bow, and comes down
      // over the eyes when he is off duty.
      Item {
        id: hat
        width: 100; height: 100
        transform: [
          Scale { origin.x: 50; origin.y: 27; xScale: 1 + 0.04 * look.down; yScale: xScale },
          Rotation { origin.x: 50; origin.y: 27; angle: -10 * look.tip - 22 * look.bow },
          Translate {
            x: -8 * look.bow
            y: -5 * look.tip - 4 * look.lift - 6 * look.bow + 15 * look.down
          }
        ]

        Shape {
          anchors.fill: parent
          preferredRendererType: Shape.CurveRenderer
          // Crown.
          ShapePath {
            strokeColor: look.hatEdge
            strokeWidth: look.m.compact ? 2.6 : 1.1
            joinStyle: ShapePath.RoundJoin
            fillGradient: LinearGradient {
              x1: 34; y1: 0; x2: 66; y2: 0
              GradientStop { position: 0; color: look.hatHi }
              GradientStop { position: 0.5; color: look.hat }
              GradientStop { position: 1; color: look.hatLo }
            }
            PathSvg { path: "M34,26 L35,8 Q35,4 39,4 H61 Q65,4 65,8 L66,26 Z" }
          }
          // Band.
          ShapePath {
            strokeWidth: -1
            strokeColor: "transparent"
            fillGradient: LinearGradient {
              x1: 34; y1: 0; x2: 66; y2: 0
              GradientStop { position: 0; color: look.m.lighter(look.m.accent, 0.1) }
              GradientStop { position: 1; color: look.m.darker(look.m.accent, 0.3) }
            }
            PathSvg { path: "M34.6,19 H65.4 L65.65,24 H34.35 Z" }
          }
          // Brim.
          ShapePath {
            strokeColor: look.hatEdge
            strokeWidth: look.m.compact ? 2.6 : 1.1
            fillGradient: LinearGradient {
              x1: 0; y1: 22; x2: 0; y2: 32
              GradientStop { position: 0; color: look.m.mix(look.hat, look.hatHi, 0.6) }
              GradientStop { position: 1; color: look.hatLo }
            }
            PathSvg { path: look.m.compact ? look.ellipse(50, 27, 30, 6) : look.ellipse(50, 27, 25, 4.5) }
          }
          // Sheen down the crown.
          ShapePath {
            fillColor: "transparent"
            strokeColor: Qt.rgba(1, 1, 1, look.m.compact ? 0 : 0.25)
            strokeWidth: 2.2
            capStyle: ShapePath.RoundCap
            PathSvg { path: "M40,7.5 L39.4,17.5" }
          }
          ShapePath {
            fillColor: "transparent"
            strokeColor: Qt.rgba(1, 1, 1, look.m.compact ? 0 : 0.16)
            strokeWidth: 1
            capStyle: ShapePath.RoundCap
            PathSvg { path: "M30,25.4 Q38,23.4 46,23.2" }
          }
        }
      }
    }
  }

  MascotBadge { m: look.m }
  MascotZzz { m: look.m; originX: 74; originY: 18 }

  function circle(cx, cy, r) {
    return "M" + (cx - r) + "," + cy + " A" + r + "," + r + " 0 1,0 " + (cx + r) + "," + cy
         + " A" + r + "," + r + " 0 1,0 " + (cx - r) + "," + cy + " Z"
  }
  function ellipse(cx, cy, rx, ry) {
    return "M" + (cx - rx) + "," + cy + " A" + rx + "," + ry + " 0 1,0 " + (cx + rx) + "," + cy
         + " A" + rx + "," + ry + " 0 1,0 " + (cx - rx) + "," + cy + " Z"
  }
  // A slanted streak through the lens at horizontal offset `dx`, cut to fit inside radius r.
  function glintPath(cx, cy, r, dx) {
    var dirX = -3 / Math.sqrt(265), dirY = 16 / Math.sqrt(265)
    var mx = 55.5 + dx, my = cy  // midpoint of the streak, shifted by dx
    var px = cx - mx, py = cy - my
    var s0 = px * dirX + py * dirY
    var d2 = px * px + py * py - s0 * s0
    if (d2 >= r * r) return "M" + mx + "," + my
    var h = Math.sqrt(r * r - d2)
    var a = Math.max(-8, s0 - h), b = Math.min(8, s0 + h)
    if (b <= a) return "M" + mx + "," + my
    return "M" + (mx + dirX * a) + "," + (my + dirY * a) + " L" + (mx + dirX * b) + "," + (my + dirY * b)
  }
}
