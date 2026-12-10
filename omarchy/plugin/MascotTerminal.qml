import QtQuick
import QtQuick.Shapes

// Terminal: a tiny retro CRT whose face glows in the theme's phosphor. It blinks a
// cursor while it listens, types its thoughts as dots, shows a progress bar while it
// works and asks Y/N before anything risky. Off, the picture collapses to a line.
MascotCanvas {
  id: look
  readonly property string phase: m.phase
  readonly property bool off: phase === "offline"
  readonly property bool tiny: m.compact

  // The set keeps the same light casing and dark glass on any theme.
  readonly property color hi: m.light ? m.solidBackground : m.foreground
  readonly property color lo: m.light ? m.foreground : m.solidBackground
  readonly property color shell: m.mix(m.mix(hi, m.warm, 0.06), lo, 0.12)
  readonly property color shellLo: m.mix(m.mix(hi, m.warm, 0.06), lo, 0.42)
  readonly property color bezel: m.mix(lo, hi, 0.26)
  property color phosphor: phase === "confirming" ? m.urgent : m.accent
  Behavior on phosphor { ColorAnimation { duration: look.m.animate ? 220 : 0 } }

  // Screen geometry (bigger and simpler at bar size).
  readonly property real sx: tiny ? 15 : 18
  readonly property real sy: 16
  readonly property real sw: tiny ? 70 : 64
  readonly property real sh: tiny ? 58 : 48
  readonly property real scx: sx + sw / 2
  readonly property real scy: sy + sh / 2

  // 1 picture on .. 0 off: the picture folds to a line when it switches off.
  property real power: off ? 0 : 1
  Behavior on power { NumberAnimation { duration: look.m.animate ? 420 : 0; easing.type: Easing.InOutCubic } }

  property real crt: 0     // offline: the leftover line breathing in and out
  property real roll: 0    // idle life: a faint refresh band rolling down the glass
  property real dots: 0    // thinking: the typing dots, 0..1 per cycle
  property real prog: 0    // acting: the progress bar
  property bool caret: true

  SequentialAnimation on crt {
    running: look.m.animate && look.off
    loops: Animation.Infinite
    NumberAnimation { from: 0; to: 1; duration: 1500; easing.type: Easing.InOutSine }
    NumberAnimation { from: 1; to: 0; duration: 1500; easing.type: Easing.InOutSine }
  }
  SequentialAnimation on roll {
    running: look.m.animate && !look.tiny && !look.off
    loops: Animation.Infinite
    NumberAnimation { from: 0; to: 1; duration: 2600; easing.type: Easing.InOutSine }
    PauseAnimation { duration: 3200 }
  }
  NumberAnimation on dots {
    running: look.m.animate && !look.tiny && look.phase === "thinking"
    from: 0; to: 1; duration: 1200
    loops: Animation.Infinite
  }
  SequentialAnimation on prog {
    running: look.m.animate && !look.tiny && look.phase === "acting"
    loops: Animation.Infinite
    NumberAnimation { from: 0; to: 1; duration: 1530; easing.type: Easing.InOutSine }
    PauseAnimation { duration: 270 }
  }
  Timer {
    interval: 500
    repeat: true
    running: look.m.animate && (look.phase === "listening" || (!look.tiny && look.phase === "confirming"))
    onTriggered: look.caret = !look.caret
    onRunningChanged: look.caret = true
  }

  MascotSoft {
    visible: !look.tiny
    cx: 50; cy: 94; rx: 30; ry: 3.2
    color: "black"
    strength: 0.32
  }

  // Stand.
  Shape {
    visible: !look.tiny
    anchors.fill: parent
    preferredRendererType: Shape.CurveRenderer
    ShapePath {
      strokeWidth: -1
      strokeColor: "transparent"
      fillGradient: LinearGradient {
        x1: 0; y1: 80; x2: 0; y2: 90
        GradientStop { position: 0; color: look.m.darker(look.shellLo, 0.25) }
        GradientStop { position: 1; color: look.shellLo }
      }
      PathSvg { path: "M38,80 L62,80 L66.5,89 L33.5,89 Z" }
    }
  }
  Rectangle {
    visible: !look.tiny
    x: 26; y: 88; width: 48; height: 5; radius: 2.5
    antialiasing: true
    gradient: Gradient {
      GradientStop { position: 0; color: look.m.mix(look.shell, look.shellLo, 0.5) }
      GradientStop { position: 1; color: look.m.darker(look.shellLo, 0.12) }
    }
  }

  // Casing.
  Rectangle {
    x: look.tiny ? 4 : 8; y: look.tiny ? 6 : 7
    width: look.tiny ? 92 : 84; height: look.tiny ? 86 : 75
    radius: 13
    antialiasing: true
    gradient: Gradient {
      GradientStop { position: 0; color: look.shell }
      GradientStop { position: 1; color: look.shellLo }
    }
  }
  Rectangle {
    visible: !look.tiny
    x: 9; y: 8; width: 82; height: 73; radius: 12
    color: "transparent"
    border.width: 1
    border.color: Qt.rgba(1, 1, 1, 0.35)
  }
  Shape {
    visible: !look.tiny
    anchors.fill: parent
    preferredRendererType: Shape.CurveRenderer
    ShapePath {
      fillColor: "transparent"
      strokeColor: Qt.rgba(1, 1, 1, 0.55)
      strokeWidth: 1.4
      capStyle: ShapePath.RoundCap
      PathSvg { path: "M17,9.3 H83" }
    }
  }

  // Bezel and glass.
  Rectangle {
    x: look.sx - 3; y: look.sy - 3
    width: look.sw + 6; height: look.sh + 6
    radius: 11
    antialiasing: true
    gradient: Gradient {
      GradientStop { position: 0; color: look.m.darker(look.bezel, 0.2) }
      GradientStop { position: 1; color: look.m.lighter(look.bezel, 0.08) }
    }
  }
  Shape {
    anchors.fill: parent
    preferredRendererType: Shape.CurveRenderer
    ShapePath {
      strokeWidth: -1
      strokeColor: "transparent"
      fillGradient: RadialGradient {
        centerX: look.scx; centerY: look.scy - 2; centerRadius: look.sw * 0.62
        focalX: look.scx; focalY: look.scy - 2
        GradientStop { position: 0; color: look.m.mix(look.m.darker(look.lo, 0.42), look.phosphor, 0.12 * look.power) }
        GradientStop { position: 1; color: look.m.darker(look.lo, 0.62) }
      }
      PathRectangle { x: look.sx; y: look.sy; width: look.sw; height: look.sh; radius: 9 }
    }
  }

  Item {
    id: screen
    x: look.sx; y: look.sy
    width: look.sw; height: look.sh
    clip: true

    Item {
      id: glass
      x: -look.sx; y: -look.sy
      width: 100; height: 100

      // Phosphor glow lighting the glass.
      MascotSoft {
        visible: !look.tiny
        cx: look.scx; cy: look.scy; rx: 30; ry: 22
        color: look.phosphor
        strength: 0.16 * look.power
      }

      // The picture. Folds into a line when the set switches off.
      Item {
        id: face
        width: 100; height: 100
        y: -look.m.bodyLift * 0.5
        visible: look.power > 0.02
        opacity: Math.min(1, look.power * 1.6)
        transform: Scale {
          origin.x: look.scx; origin.y: look.scy
          xScale: 0.3 + 0.7 * Math.min(1, look.power * 2.5)
          yScale: Math.max(0.03, look.power)
        }

        MascotEyes {
          m: look.m
          phase: look.off ? "idle" : look.phase
          leftX: 41; rightX: 59
          cy: look.tiny ? 40 : 36
          w: look.tiny ? 9 : 5.5
          h: look.tiny ? 16 : 11
          color: look.phosphor
          catchlight: false
          rangeX: look.tiny ? 4 : 6
          rangeY: look.tiny ? 4 : 5
        }

        // idle: a smile.
        Item {
          visible: !look.tiny && look.phase === "idle"
          width: 100; height: 100
          MascotSoft { cx: 50; cy: 49.5; rx: 9; ry: 4.5; color: look.phosphor; strength: 0.3 }
          Shape {
            anchors.fill: parent
            preferredRendererType: Shape.CurveRenderer
            ShapePath {
              fillColor: "transparent"
              strokeColor: look.phosphor
              strokeWidth: 2.4
              capStyle: ShapePath.RoundCap
              PathSvg { path: "M44,48 Q50,52.4 56,48" }
            }
          }
        }

        // listening: a blinking block cursor waiting for input.
        Item {
          visible: look.phase === "listening"
          opacity: look.caret ? 1 : 0
          width: 100; height: 100
          MascotSoft { visible: !look.tiny; cx: 50; cy: 49.5; rx: 6; ry: 6; color: look.phosphor; strength: 0.35 }
          Rectangle {
            x: 50 - width / 2; y: look.tiny ? 53 : 46
            width: look.tiny ? 8 : 5; height: 7; radius: 0.6
            color: look.phosphor
          }
        }

        // thinking: three dots typing out.
        Repeater {
          model: !look.tiny && look.phase === "thinking" ? 3 : 0
          Item {
            id: dot
            required property int index
            readonly property real p: (look.dots - index / 6 + 1) % 1
            readonly property real lit: p < 0.3 ? Math.sin(p / 0.3 * Math.PI / 2)
                                      : p < 0.6 ? Math.cos((p - 0.3) / 0.3 * Math.PI / 2) : 0
            width: 100; height: 100
            y: -1.2 * lit
            opacity: 0.2 + 0.8 * lit
            MascotSoft { cx: 43 + dot.index * 7; cy: 50; rx: 4.2; color: look.phosphor; strength: 0.4 }
            Rectangle {
              x: 43 + dot.index * 7 - 1.9; y: 50 - 1.9
              width: 3.8; height: 3.8; radius: 1.9
              antialiasing: true
              color: look.phosphor
            }
          }
        }

        // speaking: voice bars.
        Item {
          visible: look.phase === "speaking"
          width: 100; height: 100
          MascotSoft { visible: !look.tiny; cx: 50; cy: 50; rx: 9; ry: 6; color: look.phosphor; strength: 0.3 }
          Repeater {
            model: [7, 13, 9]
            Rectangle {
              required property var modelData
              required property int index
              readonly property real k: index === 1 ? look.m.speakPulse : 1.3 - look.m.speakPulse
              x: 50 + (index - 1) * (look.tiny ? 9 : 4.4) - width / 2
              y: (look.tiny ? 56 : 50) - height / 2
              width: look.tiny ? 5 : 2.75
              height: modelData * (look.tiny ? 1 : 0.6) * (0.35 + 0.95 * k)
              radius: width / 2
              antialiasing: true
              color: look.phosphor
            }
          }
        }

        // acting: a progress bar filling in a loop.
        Item {
          visible: !look.tiny && look.phase === "acting"
          width: 100; height: 100
          Rectangle {
            x: 31; y: 47; width: 38; height: 6; radius: 1.2
            color: "transparent"
            border.width: 1.3
            border.color: look.phosphor
          }
          MascotSoft {
            cx: 32.5 + 35 * look.prog; cy: 50; rx: 5; ry: 4
            color: look.phosphor
            strength: 0.5 * Math.sin(Math.min(1, look.prog / 0.98) * Math.PI)
          }
          Rectangle {
            x: 32.5; y: 48.5; width: 35 * look.prog; height: 3
            color: look.phosphor
          }
        }

        // confirming: the question, waiting on a cursor.
        Item {
          visible: !look.tiny && look.phase === "confirming"
          width: 100; height: 100
          MascotSoft { cx: 50; cy: 50.5; rx: 14; ry: 5.5; color: look.phosphor; strength: 0.3 }
          Text {
            id: yn
            x: 48 - width / 2
            y: 50.6 - height / 2
            textFormat: Text.PlainText
            text: "Y/N?"
            color: look.phosphor
            font.family: "monospace"
            font.pixelSize: 17  // drawn at 2x and halved: crisp at every size
            font.weight: Font.Bold
            scale: 0.5
          }
          Rectangle {
            x: 48 + yn.width / 4 + 0.8; y: 46.8
            width: 3.2; height: 7
            color: look.phosphor
            opacity: look.caret ? 1 : 0
          }
        }
      }

      // offline: the collapsed picture, a line glowing on and off.
      Item {
        visible: look.off && look.power < 0.5
        width: 100; height: 100
        opacity: 0.15 + 0.45 * look.crt
        transform: Scale { origin.x: look.scx; origin.y: look.scy; xScale: 0.3 + 0.7 * look.crt }
        MascotSoft { visible: !look.tiny; cx: look.scx; cy: look.scy; rx: 30; ry: 4; color: look.hi; strength: 0.5 }
        Rectangle {
          x: look.scx - 28; y: look.scy - 0.8
          width: 56; height: look.tiny ? 4 : 1.6
          radius: height / 2
          color: look.hi
        }
      }

      // Refresh band rolling down the glass.
      Rectangle {
        visible: !look.tiny && !look.off
        x: look.sx; width: look.sw; height: 12
        y: look.sy - 12 + (look.sh + 12) * look.roll
        gradient: Gradient {
          GradientStop { position: 0; color: look.m.alpha(look.phosphor, 0) }
          GradientStop { position: 0.75; color: look.m.alpha(look.phosphor, 0.07) }
          GradientStop { position: 1; color: look.m.alpha(look.phosphor, 0) }
        }
      }

      // Scanlines, spaced so they stay crisp at every size.
      Repeater {
        model: look.tiny ? 0 : Math.round(look.sh / Math.max(2.4, 260 / look.m.size))
        Rectangle {
          required property int index
          readonly property real gap: look.sh / Math.round(look.sh / Math.max(2.4, 260 / look.m.size))
          readonly property real ly: index * gap + gap * 0.3
          readonly property real edge: Math.min(ly, look.sh - ly - 1)
          readonly property real inset: edge < 9 ? 9 - Math.sqrt(Math.max(0, 81 - (9 - edge) * (9 - edge))) : 0
          x: look.sx + inset; y: look.sy + ly
          width: look.sw - inset * 2; height: Math.min(1, gap * 0.42)
          color: "black"
          opacity: 0.28
        }
      }

      // Glare on the curved glass.
      Shape {
        visible: !look.tiny
        anchors.fill: parent
        preferredRendererType: Shape.CurveRenderer
        ShapePath {
          fillColor: "transparent"
          strokeColor: Qt.rgba(1, 1, 1, 0.12)
          strokeWidth: 5
          capStyle: ShapePath.RoundCap
          PathSvg { path: "M23,25 Q30,19.5 43,19" }
        }
      }
    }
  }

  // Grille and power light.
  Repeater {
    model: look.tiny ? 0 : 4
    Rectangle {
      required property int index
      x: 21 + index * 5.6; y: 72; width: 3.6; height: 3.4; radius: 1.2
      gradient: Gradient {
        GradientStop { position: 0; color: look.m.darker(look.shellLo, 0.3) }
        GradientStop { position: 1; color: look.m.mix(look.shellLo, look.shell, 0.3) }
      }
    }
  }
  MascotSoft {
    visible: !look.tiny
    cx: 79; cy: 73.5; rx: 6
    color: look.phosphor
    strength: 0.55 * look.power
  }
  Rectangle {
    visible: !look.tiny
    x: 79 - 2.2; y: 73.5 - 2.2; width: 4.4; height: 4.4; radius: 2.2
    antialiasing: true
    color: look.m.mix(look.m.darker(look.shellLo, 0.3), look.m.lighter(look.phosphor, 0.15), look.power)
    border.width: 0.6
    border.color: look.m.darker(look.shellLo, 0.35)
  }

  MascotBadge {
    m: look.m
    visible: look.tiny && look.phase === "confirming"
  }
  MascotZzz { m: look.m; originX: 80; originY: 18 }
}
