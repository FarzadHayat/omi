import QtQuick
import QtQuick.Shapes

// A pair of eyes that change shape with the phase, shared by the looks:
//   idle / thinking  pills that blink        listening  bigger, with a catchlight
//   acting           narrowed, brows-in      confirming  one eye raised
//   speaking         happy ^ ^ arcs          offline     closed, sleepy curves
// Follows the gaze and eases between shapes. Fills the canvas; canvas units.
Item {
  id: eyes
  required property Item m
  property real leftX: 38
  property real rightX: 62
  property real cy: 47
  property real w: 9
  property real h: 20
  property color color: m.eyeColor
  property bool glow: !m.compact
  property bool catchlight: true
  property real rangeX: 6
  property real rangeY: 5
  property string phase: m.phase  // a look may show other eyes than its phase

  width: 100
  height: 100
  x: m.gazeX * rangeX
  y: m.gazeY * rangeY
  Behavior on x { enabled: eyes.m.animate && eyes.m.phase !== "thinking"; NumberAnimation { duration: 140; easing.type: Easing.OutCubic } }
  Behavior on y { enabled: eyes.m.animate && eyes.m.phase !== "thinking"; NumberAnimation { duration: 140; easing.type: Easing.OutCubic } }

  readonly property bool arcs: phase === "speaking" || phase === "offline"
  readonly property int dur: m.animate ? 170 : 0

  Repeater {
    model: 2
    Item {
      id: eye
      required property int index
      readonly property bool isRight: index === 1
      readonly property real cx: isRight ? eyes.rightX : eyes.leftX
      readonly property real ew: eyes.w * (eyes.phase === "listening" ? 1.12 : eyes.phase === "acting" ? 1.05 : 1)
      readonly property real eh: {
        var k = 1
        if (eyes.phase === "listening") k = 1.2
        else if (eyes.phase === "acting") k = 0.42
        else if (eyes.phase === "confirming" && isRight) k = 0.72
        var blinks = eyes.phase !== "listening" && eyes.phase !== "acting"
        return Math.max(eyes.w * 0.35, eyes.h * k * (blinks ? eyes.m.blinkFactor : 1))
      }
      readonly property real ecy: {
        if (eyes.phase === "acting") return eyes.cy + eyes.h * 0.1
        if (eyes.phase === "confirming" && isRight) return eyes.cy - eyes.h * 0.2
        return eyes.cy
      }
      anchors.fill: parent

      MascotSoft {
        visible: eyes.glow && !eyes.arcs
        cx: eye.cx
        cy: eye.ecy
        rx: eye.ew * 1.5
        ry: Math.max(eye.ew * 1.3, eye.eh * 0.95)
        color: eyes.color
        strength: 0.42
      }

      Rectangle {
        visible: !eyes.arcs
        x: eye.cx - width / 2
        y: eye.ecy - height / 2
        width: eye.ew
        height: eye.eh
        radius: Math.min(width, height) / 2
        color: eyes.color
        antialiasing: true
        rotation: eyes.phase === "acting" ? (eye.isRight ? -12 : 12) : 0
        Behavior on width { NumberAnimation { duration: eyes.dur; easing.type: Easing.OutCubic } }
        Behavior on y { NumberAnimation { duration: eyes.dur; easing.type: Easing.OutCubic } }
        Behavior on rotation { NumberAnimation { duration: eyes.dur; easing.type: Easing.OutCubic } }
      }

      Rectangle {
        visible: eyes.catchlight && eyes.phase === "listening" && !eyes.m.compact
        width: eye.ew * 0.4
        height: width
        radius: width / 2
        x: eye.cx - eye.ew * 0.14 - width / 2
        y: eye.ecy - eye.eh * 0.26 - height / 2
        color: "white"
        opacity: 0.85
      }

      Shape {
        visible: eyes.arcs
        anchors.fill: parent
        preferredRendererType: Shape.CurveRenderer
        ShapePath {
          fillColor: "transparent"
          strokeColor: eyes.color
          strokeWidth: eyes.w * (eyes.phase === "speaking" ? 0.64 : 0.55)
          capStyle: ShapePath.RoundCap
          PathSvg {
            path: {
              var x = eye.cx, w = eyes.w, h = eyes.h, cy = eyes.cy
              if (eyes.phase === "speaking")
                return "M" + (x - w * 0.95) + "," + (cy + h * 0.18) + " Q" + x + "," + (cy - h * 0.55) + " " + (x + w * 0.95) + "," + (cy + h * 0.18)
              return "M" + (x - w * 0.9) + "," + (cy + 1) + " Q" + x + "," + (cy + w * 0.85) + " " + (x + w * 0.9) + "," + (cy + 1)
            }
          }
        }
      }
    }
  }
}
