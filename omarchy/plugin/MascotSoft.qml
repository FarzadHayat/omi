import QtQuick
import QtQuick.Shapes

// A soft round glow or shadow: colour at the centre fading to nothing at the edge.
// Cheaper and sharper at every size than blurring a layer. Canvas units.
Shape {
  id: soft
  property real cx: 50
  property real cy: 50
  property real rx: 20
  property real ry: rx
  property color color: "black"
  property real strength: 0.5  // opacity at the centre
  property real core: 0.0      // 0..1: how far out the colour stays solid before fading

  x: cx - rx
  y: cy - rx
  width: rx * 2
  height: rx * 2
  transform: Scale { origin.x: soft.rx; origin.y: soft.rx; yScale: soft.ry / Math.max(0.01, soft.rx) }
  preferredRendererType: Shape.CurveRenderer

  ShapePath {
    strokeWidth: -1
    strokeColor: "transparent"
    fillGradient: RadialGradient {
      centerX: soft.rx
      centerY: soft.rx
      centerRadius: soft.rx
      focalX: soft.rx
      focalY: soft.rx
      GradientStop { position: 0; color: Qt.rgba(soft.color.r, soft.color.g, soft.color.b, soft.strength) }
      GradientStop { position: Math.max(0.01, soft.core); color: Qt.rgba(soft.color.r, soft.color.g, soft.color.b, soft.strength * (soft.core > 0 ? 1 : 0.85)) }
      GradientStop { position: 0.55 + soft.core * 0.3; color: Qt.rgba(soft.color.r, soft.color.g, soft.color.b, soft.strength * 0.35) }
      GradientStop { position: 1; color: Qt.rgba(soft.color.r, soft.color.g, soft.color.b, 0) }
    }
    PathRectangle { x: 0; y: 0; width: soft.width; height: soft.height }
  }
}
