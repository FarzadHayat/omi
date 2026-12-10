import QtQuick
import qs.Commons
import qs.Commons as Commons

// Omi on screen. The bar icon, the panel hero and the floating companion all draw
// through this item, which loads the look picked in Settings (ui.mascot) from
// Mascot<Name>.qml. Every look gets the same phase, theme colors and gaze, and the
// timing lives here (blink, thinking glance, voice pulse) so they all feel alive alike.
//
// Each look draws on a 100 x 100 canvas scaled to `size`, and shows every phase with
// a distinct expression (never colour alone):
//   offline, idle, listening, thinking, speaking, acting, confirming
Item {
  id: root

  property string persona: "omi"
  property string phase: "idle"
  property real size: Style.font.icon
  property color foreground: "white"
  property color accent: "deepskyblue"
  property color urgent: "orangered"
  property color background: "black"
  property color warm: Commons.Color.warning  // the theme's yellow
  // Normalized gaze vector [-1, 1] toward a target on screen.
  property real lookX: 0
  property real lookY: 0
  property bool showHalo: false  // the floating companion: room for halos and shadows

  implicitWidth: size
  implicitHeight: size
  width: size
  height: size

  readonly property var personas: ["omi", "owl", "terminal", "butler", "sticky", "cat", "ghost", "dog"]
  readonly property string look: personas.indexOf(persona) >= 0 ? persona : "omi"

  readonly property bool animate: visible && !Style.reduceMotion
  readonly property bool compact: size < 28  // bar size: drop fine detail, thicken lines
  // Theme surfaces can be translucent (Liquid Glass); faces and visors stay opaque.
  readonly property color solidBackground: Qt.rgba(background.r, background.g, background.b, 1.0)
  readonly property bool light: luminance(solidBackground) > 0.5

  property real blinkFactor: 1.0      // 1 open, 0.08 closed
  property real thinkGlanceX: 0.0
  property real thinkGlanceY: 0.0
  property real speakPulse: 0.35      // 0.25..1, follows a talking rhythm while speaking
  property real breath: 0.0           // 0..1..0 slow idle breathing, every look may use it
  property real posture: phase === "listening" ? 1 : phase === "confirming" ? -0.6 : 0
  Behavior on posture {
    NumberAnimation { duration: root.animate ? Style.duration(240) : 0; easing.type: Easing.OutBack }
  }

  // Perk up as the mic opens, nod along with speech, and lean back for a question.
  readonly property real bodyLift: animate ? (compact ? 0.5 : 1) * (5.5 * posture +
    (phase === "speaking" ? 9 * (speakPulse - 0.25) : 0)) : 0

  readonly property real gazeX: phase === "thinking" ? thinkGlanceX : Math.max(-1, Math.min(1, lookX))
  readonly property real gazeY: phase === "thinking" ? thinkGlanceY : Math.max(-1, Math.min(1, lookY))

  readonly property color bodyColor: {
    if (phase === "offline") return mix(foreground, solidBackground, 0.62)
    if (phase === "confirming") return urgent
    if (phase === "listening" || phase === "acting") return accent
    return foreground
  }
  readonly property color eyeColor: {
    if (phase === "offline") return mix(foreground, solidBackground, 0.55)
    if (phase === "confirming") return urgent
    if (phase === "listening" || phase === "acting") return accent
    return foreground
  }

  // Colour helpers for the looks (all in 0..1 sRGB).
  function mix(a, b, t) {
    return Qt.rgba(a.r + (b.r - a.r) * t, a.g + (b.g - a.g) * t, a.b + (b.b - a.b) * t, a.a + (b.a - a.a) * t)
  }
  function lighter(c, t) { return mix(c, Qt.rgba(1, 1, 1, c.a), t) }
  function darker(c, t) { return mix(c, Qt.rgba(0, 0, 0, c.a), t) }
  function alpha(c, a) { return Qt.rgba(c.r, c.g, c.b, a) }
  function luminance(c) { return 0.2126 * c.r + 0.7152 * c.g + 0.0722 * c.b }

  Timer {
    interval: 3400
    running: root.animate && root.phase !== "offline" && root.phase !== "listening"
    repeat: true
    onTriggered: {
      blinkAnim.restart()
      interval = 2800 + Math.round(Math.random() * 2600)
    }
  }

  SequentialAnimation {
    id: blinkAnim
    onStopped: root.blinkFactor = 1
    NumberAnimation { target: root; property: "blinkFactor"; to: 0.08; duration: Style.duration(75); easing.type: Easing.OutCubic }
    NumberAnimation { target: root; property: "blinkFactor"; to: 1.0; duration: Style.duration(120); easing.type: Easing.OutCubic }
  }

  SequentialAnimation {
    running: root.animate && root.phase === "thinking"
    loops: Animation.Infinite
    onStopped: { root.thinkGlanceX = 0; root.thinkGlanceY = 0 }
    ParallelAnimation {
      NumberAnimation { target: root; property: "thinkGlanceX"; to: -0.75; duration: 320; easing.type: Easing.InOutCubic }
      NumberAnimation { target: root; property: "thinkGlanceY"; to: -0.55; duration: 320; easing.type: Easing.InOutCubic }
    }
    PauseAnimation { duration: 420 }
    ParallelAnimation {
      NumberAnimation { target: root; property: "thinkGlanceX"; to: 0.75; duration: 360; easing.type: Easing.InOutCubic }
      NumberAnimation { target: root; property: "thinkGlanceY"; to: -0.45; duration: 360; easing.type: Easing.InOutCubic }
    }
    PauseAnimation { duration: 420 }
    ParallelAnimation {
      NumberAnimation { target: root; property: "thinkGlanceX"; to: 0.0; duration: 280; easing.type: Easing.InOutCubic }
      NumberAnimation { target: root; property: "thinkGlanceY"; to: 0.0; duration: 280; easing.type: Easing.InOutCubic }
    }
    PauseAnimation { duration: 300 }
  }

  SequentialAnimation {
    running: root.animate && root.phase === "speaking"
    loops: Animation.Infinite
    onStopped: root.speakPulse = 0.35
    NumberAnimation { target: root; property: "speakPulse"; to: 1.0; duration: 150; easing.type: Easing.OutCubic }
    NumberAnimation { target: root; property: "speakPulse"; to: 0.35; duration: 130; easing.type: Easing.InOutSine }
    NumberAnimation { target: root; property: "speakPulse"; to: 0.8; duration: 120; easing.type: Easing.OutCubic }
    NumberAnimation { target: root; property: "speakPulse"; to: 0.25; duration: 160; easing.type: Easing.InOutSine }
    NumberAnimation { target: root; property: "speakPulse"; to: 0.65; duration: 110; easing.type: Easing.OutCubic }
    NumberAnimation { target: root; property: "speakPulse"; to: 0.3; duration: 150; easing.type: Easing.InOutSine }
  }

  SequentialAnimation {
    running: root.animate && !root.compact
    loops: Animation.Infinite
    onStopped: root.breath = 0
    NumberAnimation { target: root; property: "breath"; from: 0; to: 1; duration: 2100; easing.type: Easing.InOutSine }
    NumberAnimation { target: root; property: "breath"; from: 1; to: 0; duration: 2100; easing.type: Easing.InOutSine }
  }

  onAnimateChanged: {
    if (!animate) blinkAnim.stop()
  }

  Loader {
    id: loader
    anchors.fill: parent
    function load() {
      setSource("Mascot" + root.look.charAt(0).toUpperCase() + root.look.slice(1) + ".qml", { m: root })
    }
    Component.onCompleted: load()
    Connections {
      target: root
      function onLookChanged() { loader.load() }
    }
  }
}
