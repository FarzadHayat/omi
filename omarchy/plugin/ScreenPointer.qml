import QtQuick
import qs.Commons
import qs.Commons as Commons
import "Pointer.js" as Pointer

// What Omi draws on screen when it points at, clicks, types into or scrolls
// something: a trail from Omi to the target, a frame around the target, a mark for
// the action and a label chip. Each mascot look has its own style (Pointer.js).
//
// Motion is only there to explain: the trail draws out from Omi to the target, the
// frame lands on it, a click leaves one ripple, typing shows a caret, scrolling
// nudges in its direction. Then everything holds still. Reduced motion skips it all.
Item {
  id: root

  property string persona: "omi"
  property var target: null          // { action, x, y, w, h, label, dy } or null
  property real originX: 0           // Omi's centre
  property real originY: 0
  property real originRadius: 30     // trail starts at this distance from Omi's centre
  property bool live: true           // false while the overlay is off screen
  property var strings: null

  property color foreground: "white"
  property color accent: "deepskyblue"
  property color urgent: "orangered"
  property color warm: "gold"
  property color background: "black"

  readonly property var style: Pointer.styleFor(persona)
  readonly property bool shown: target !== null
  readonly property string action: target ? target.action : ""
  readonly property bool animate: live && !Style.reduceMotion
  readonly property real u: Math.max(1, Style.space(10) / 10)
  readonly property real screenW: width > 0 ? width : 1920
  readonly property real screenH: height > 0 ? height : 1080

  // ---- Colours ----
  readonly property color solidBackground: Qt.rgba(background.r, background.g, background.b, 1)
  readonly property color tone: toneColor(style.tone)
  // Every stroke gets a thin halo in the background colour so it reads over any app.
  readonly property color halo: alpha(solidBackground, 0.78)
  readonly property color onTone: luminance(tone) > 0.45 ? mix(tone, Qt.rgba(0, 0, 0, 1), 0.82) : mix(tone, Qt.rgba(1, 1, 1, 1), 0.9)

  function mix(a, b, t) { return Qt.rgba(a.r + (b.r - a.r) * t, a.g + (b.g - a.g) * t, a.b + (b.b - a.b) * t, 1) }
  function alpha(c, a) { return Qt.rgba(c.r, c.g, c.b, a) }
  function luminance(c) { return 0.2126 * c.r + 0.7152 * c.g + 0.0722 * c.b }
  function toneColor(name) {
    if (name === "warm") return warm
    if (name === "amber") return mix(warm, foreground, 0.3)
    if (name === "pink") return mix(urgent, Qt.rgba(1, 1, 1, 1), 0.4)
    if (name === "fur") return mix(warm, foreground, 0.32)
    if (name === "pale") return mix(foreground, Qt.rgba(1, 1, 1, 1), 0.35)
    return accent
  }

  // ---- Geometry ----
  readonly property real tx: target ? Math.max(12, Math.min(screenW - 12, target.x)) : 0
  readonly property real ty: target ? Math.max(12, Math.min(screenH - 12, target.y)) : 0
  // A region (a button, a window) or just a spot.
  readonly property bool region: target !== null && target.w > 30 && target.h > 14
  readonly property real pad: 6 * u
  readonly property var box: {
    var w = region ? Math.min(target.w, screenW - 24) + 2 * pad : 40 * u
    var h = region ? Math.min(target.h, screenH - 24) + 2 * pad : 40 * u
    return { x: tx - w / 2, y: ty - h / 2, w: w, h: h }
  }
  readonly property real dist: Math.sqrt((tx - originX) * (tx - originX) + (ty - originY) * (ty - originY))
  // A trail only when the target is far enough from Omi to fit one.
  readonly property bool drawn: shown && action !== "move" && dist > originRadius + Math.max(box.w, box.h) / 2 + 40 * u

  // ---- Animation state ----
  property real travel: 1    // 0..1 the trail drawing out from Omi
  property real arrive: 1    // 0..1 the frame landing on the target
  property real ripple: 1    // 0..1 one click ripple
  readonly property string key: target ? [target.action, target.x, target.y, target.w, target.h].join(",") : ""

  onKeyChanged: restart()
  onLiveChanged: if (!live) entrance.complete()
  Component.onCompleted: restart()

  function restart() {
    entrance.stop()
    if (!shown) return
    if (!animate) {
      travel = 1; arrive = 1; ripple = 1
      canvas.requestPaint()
      return
    }
    travel = drawn ? 0 : 1
    arrive = 0
    ripple = action === "click" ? 0 : 1
    entrance.start()
  }

  SequentialAnimation {
    id: entrance
    NumberAnimation { target: root; property: "travel"; to: 1; duration: root.drawn ? Style.duration(340) : 0; easing.type: Easing.OutCubic }
    NumberAnimation { target: root; property: "arrive"; to: 1; duration: Style.duration(root.style.frame === "scribble" ? 380 : 220); easing.type: root.style.frame === "scribble" ? Easing.InOutSine : Easing.OutBack }
    NumberAnimation { target: root; property: "ripple"; to: 1; duration: root.action === "click" ? Style.duration(560) : 0; easing.type: Easing.OutCubic }
  }

  onTravelChanged: canvas.requestPaint()
  onArriveChanged: canvas.requestPaint()
  onRippleChanged: canvas.requestPaint()
  onStyleChanged: canvas.requestPaint()
  onBoxChanged: canvas.requestPaint()
  onOriginXChanged: canvas.requestPaint()
  onOriginYChanged: canvas.requestPaint()
  onToneChanged: canvas.requestPaint()
  onShownChanged: canvas.requestPaint()

  // ---- Trail, tip, frame and click mark ----
  Canvas {
    id: canvas
    objectName: "omiPointerCanvas"
    anchors.fill: parent
    visible: root.shown
    renderStrategy: Canvas.Cooperative

    onPaint: {
      var ctx = getContext("2d")
      ctx.reset()
      if (!root.shown) return
      var st = root.style
      var b = root.box
      if (root.action === "point" && root.region) drawScrim(ctx, b)
      if (root.drawn) {
        var ends = trailEnds(st, b)
        var pts = Pointer.trailPoints(st, ends.s, ends.e, b)
        var lens = Pointer.lengths(pts)
        drawTrail(ctx, st, pts, lens, root.travel)
        if (root.travel > 0.98) drawTip(ctx, st, Pointer.at(pts, lens, lens[lens.length - 1]))
      }
      // A scroll shows its chevrons alone; a frame round them only adds noise.
      if (root.action === "move") drawSpot(ctx)
      else if (root.action !== "scroll" && root.arrive > 0) drawFrame(ctx, st, b, root.arrive)
      if (root.action === "click" && root.ripple > 0 && root.ripple < 1) drawRipple(ctx, st, b, root.ripple)
      else if (root.action === "click" && root.ripple >= 1 && st.ripple === "paw") drawPaw(ctx, b.x + b.w / 2, b.y + b.h / 2, -0.3, 1.2 * root.u * (st.paw || 1), root.tone, 1)
    }

    function trailEnds(st, b) {
      var u = root.u
      var gap = 8 * u
      var cx = b.x + b.w / 2, cy = b.y + b.h / 2
      if (st.trail === "elbow") {
        var e
        if (root.originX > b.x - gap && root.originX < b.x + b.w + gap) {
          e = { x: root.originX, y: root.originY < cy ? b.y + b.h + gap : b.y - gap }
        } else {
          e = { x: root.originX > cx ? b.x + b.w + gap : b.x - gap, y: cy }
          // Level with Omi: leave from its side in one straight run, not a
          // tiny climb and turn that reads as a kink.
          var off = cy - root.originY
          if (Math.abs(off) < root.originRadius) {
            var side = e.x < root.originX ? -1 : 1
            return { s: { x: root.originX + side * Math.sqrt(root.originRadius * root.originRadius - off * off), y: cy }, e: e }
          }
        }
        var up = e.y < root.originY ? -1 : 1
        return { s: { x: root.originX, y: root.originY + up * root.originRadius }, e: e }
      }
      var end = Pointer.edgePoint(root.originX, root.originY, b, gap)
      var c = Pointer.bowPoint({ x: root.originX, y: root.originY }, end, st.bend || 0)
      var dx = c.x - root.originX, dy = c.y - root.originY
      var l = Math.max(1, Math.sqrt(dx * dx + dy * dy))
      return { s: { x: root.originX + dx / l * root.originRadius, y: root.originY + dy / l * root.originRadius }, e: end }
    }

    function path(ctx, pts) {
      ctx.beginPath()
      ctx.moveTo(pts[0].x, pts[0].y)
      for (var i = 1; i < pts.length; i++) ctx.lineTo(pts[i].x, pts[i].y)
    }

    function haloStroke(ctx, width, color) {
      ctx.lineWidth = width + 3 * root.u
      ctx.strokeStyle = root.halo
      ctx.stroke()
      ctx.lineWidth = width
      ctx.strokeStyle = color
      ctx.stroke()
    }

    function fading(ctx, a, z, from) {
      var g = ctx.createLinearGradient(a.x, a.y, z.x, z.y)
      g.addColorStop(0, root.alpha(root.tone, from))
      g.addColorStop(1, root.tone)
      return g
    }

    function drawScrim(ctx, b) {
      // Dim everything but the target, a little, so the eye goes there.
      ctx.save()
      ctx.fillStyle = root.alpha(root.solidBackground, 0.22 * root.arrive)
      ctx.fillRect(0, 0, root.screenW, root.screenH)
      ctx.globalCompositeOperation = "destination-out"
      ctx.fillStyle = "black"
      roundRect(ctx, b.x, b.y, b.w, b.h, 8 * root.u)
      ctx.fill()
      ctx.restore()
    }

    function roundRect(ctx, x, y, w, h, r) {
      r = Math.max(0, Math.min(r, w / 2, h / 2))
      ctx.beginPath()
      ctx.moveTo(x + r, y)
      ctx.lineTo(x + w - r, y)
      ctx.arcTo(x + w, y, x + w, y + r, r)
      ctx.lineTo(x + w, y + h - r)
      ctx.arcTo(x + w, y + h, x + w - r, y + h, r)
      ctx.lineTo(x + r, y + h)
      ctx.arcTo(x, y + h, x, y + h - r, r)
      ctx.lineTo(x, y + r)
      ctx.arcTo(x, y, x + r, y, r)
      ctx.closePath()
    }

    function drawTrail(ctx, st, pts, lens, share) {
      var u = root.u
      var total = lens[lens.length - 1]
      var shown = Pointer.cut(pts, lens, share)
      var last = shown[shown.length - 1]
      ctx.save()
      ctx.lineCap = "round"
      ctx.lineJoin = "round"
      var i, d, p
      if (st.trail === "arc" || st.trail === "line") {
        path(ctx, shown)
        var w = st.trail === "arc" ? 4.5 * u : 2.2 * u
        ctx.lineWidth = w + 3 * u
        ctx.strokeStyle = root.halo
        ctx.stroke()
        ctx.lineWidth = w
        ctx.strokeStyle = fading(ctx, pts[0], last, st.trail === "arc" ? 0.25 : 0.45)
        ctx.stroke()
      } else if (st.trail === "marker") {
        path(ctx, shown)
        haloStroke(ctx, 5 * u, root.alpha(root.tone, 0.92))
      } else if (st.trail === "elbow") {
        path(ctx, shown)
        ctx.lineCap = "butt"
        ctx.lineWidth = 5.5 * u
        ctx.strokeStyle = root.halo
        ctx.stroke()
        ctx.setLineDash([8 * u, 5 * u])
        ctx.lineWidth = 2.5 * u
        ctx.strokeStyle = root.tone
        ctx.stroke()
        ctx.setLineDash([])
        // A square "node" where it leaves Omi.
        var n = 5 * u
        ctx.fillStyle = root.tone
        ctx.strokeStyle = root.halo
        ctx.lineWidth = 2 * u
        ctx.strokeRect(pts[0].x - n / 2, pts[0].y - n / 2, n, n)
        ctx.fillRect(pts[0].x - n / 2, pts[0].y - n / 2, n, n)
      } else if (st.trail === "dots") {
        // Owl: a flight of dots that grow toward the target.
        var gap = 15 * u
        for (d = gap * 0.5; d <= total * share; d += gap) {
          p = Pointer.at(pts, lens, d)
          var r = (1.6 + 2.8 * d / total) * u
          dot(ctx, p.x, p.y, r, root.alpha(root.tone, 0.5 + 0.5 * d / total))
        }
      } else if (st.trail === "wisp") {
        // Ghost: soft puffs that thicken and brighten as they reach the target.
        ctx.shadowColor = root.alpha(root.tone, 0.7)
        ctx.shadowBlur = 12 * u
        var step = 13 * u
        for (d = step; d <= total * share; d += step) {
          p = Pointer.at(pts, lens, d)
          var k = d / total
          var wr = (2 + 5 * k) * u
          ctx.beginPath()
          ctx.arc(p.x + Math.sin(d / 9) * 2 * u, p.y, wr, 0, Math.PI * 2)
          ctx.fillStyle = root.alpha(root.tone, 0.12 + 0.5 * k)
          ctx.fill()
        }
      } else if (st.trail === "paws") {
        // Cat and dog: footprints, left and right, walking to the target.
        var stride = (st.stride || 28) * u
        var side = 1
        for (d = stride * 0.6; d <= total * share - stride * 0.3; d += stride / 2) {
          p = Pointer.at(pts, lens, d)
          var off = (st.spread || 6) * u * side
          var px = p.x - Math.sin(p.angle) * off
          var py = p.y + Math.cos(p.angle) * off
          drawPaw(ctx, px, py, p.angle + Math.PI / 2, (st.paw || 1) * u * (0.75 + 0.25 * d / total), root.tone, 0.55 + 0.45 * d / total)
          side = -side
        }
      }
      ctx.restore()
    }

    function dot(ctx, x, y, r, color) {
      ctx.beginPath()
      ctx.arc(x, y, r + 1.5 * root.u, 0, Math.PI * 2)
      ctx.fillStyle = root.halo
      ctx.fill()
      ctx.beginPath()
      ctx.arc(x, y, r, 0, Math.PI * 2)
      ctx.fillStyle = color
      ctx.fill()
    }

    // A paw print facing `angle` (toes forward), `s` about 1 at normal size.
    function drawPaw(ctx, x, y, angle, s, color, a) {
      ctx.save()
      ctx.translate(x, y)
      ctx.rotate(angle)
      ctx.globalAlpha = a
      var parts = [[0, 1.6, 3.4, 2.8], [-3.6, -2.6, 1.5, 1.8], [-1.25, -4.6, 1.5, 1.8], [1.25, -4.6, 1.5, 1.8], [3.6, -2.6, 1.5, 1.8]]
      for (var pass = 0; pass < 2; pass++) {
        for (var i = 0; i < parts.length; i++) {
          var q = parts[i]
          ctx.beginPath()
          var grow = pass === 0 ? 1.3 : 0
          ellipse(ctx, q[0] * s, q[1] * s, q[2] * s + grow, q[3] * s + grow)
          ctx.fillStyle = pass === 0 ? root.halo : color
          ctx.fill()
        }
      }
      ctx.restore()
    }

    function ellipse(ctx, x, y, rx, ry) {
      ctx.save()
      ctx.translate(x, y)
      ctx.scale(rx, ry)
      ctx.arc(0, 0, 1, 0, Math.PI * 2)
      ctx.restore()
    }

    function drawTip(ctx, st, p) {
      var u = root.u
      ctx.save()
      ctx.translate(p.x, p.y)
      ctx.rotate(p.angle)
      ctx.lineJoin = "round"
      ctx.lineCap = "round"
      if (st.tip === "arrow") {
        ctx.beginPath()
        ctx.moveTo(2 * u, 0)
        ctx.lineTo(-14 * u, -8 * u)
        ctx.quadraticCurveTo(-10 * u, 0, -14 * u, 8 * u)
        ctx.closePath()
        ctx.lineWidth = 3 * u
        ctx.strokeStyle = root.halo
        ctx.stroke()
        ctx.fillStyle = root.tone
        ctx.fill()
      } else if (st.tip === "dot") {
        dot(ctx, 0, 0, 5 * u, root.tone)
      } else if (st.tip === "chevron") {
        ctx.beginPath()
        ctx.moveTo(-9 * u, -7 * u)
        ctx.lineTo(0, 0)
        ctx.lineTo(-9 * u, 7 * u)
        ctx.lineCap = "square"
        ctx.lineJoin = "miter"
        haloStroke(ctx, 2.5 * u, root.tone)
      } else if (st.tip === "diamond") {
        ctx.beginPath()
        ctx.moveTo(1 * u, 0)
        ctx.lineTo(-6 * u, -5 * u)
        ctx.lineTo(-13 * u, 0)
        ctx.lineTo(-6 * u, 5 * u)
        ctx.closePath()
        ctx.lineWidth = 2.5 * u
        ctx.strokeStyle = root.halo
        ctx.stroke()
        ctx.fillStyle = root.tone
        ctx.fill()
      } else if (st.tip === "scrawl") {
        ctx.beginPath()
        ctx.moveTo(-13 * u, -9 * u)
        ctx.quadraticCurveTo(-5 * u, -3 * u, 1 * u, 0)
        ctx.quadraticCurveTo(-6 * u, 4 * u, -11 * u, 11 * u)
        haloStroke(ctx, 5 * u, root.alpha(root.tone, 0.92))
      }
      ctx.restore()
    }

    // The frame lands on the target: it settles from a little larger, or for Sticky
    // is circled by hand.
    function drawFrame(ctx, st, b, a) {
      var u = root.u
      var cx = b.x + b.w / 2, cy = b.y + b.h / 2
      ctx.save()
      ctx.lineCap = "round"
      ctx.lineJoin = "round"
      if (st.frame !== "scribble") {
        var s = 1 + 0.18 * (1 - a)
        ctx.translate(cx, cy)
        ctx.scale(s, s)
        ctx.translate(-cx, -cy)
        ctx.globalAlpha = Math.min(1, a * 1.4)
      }
      var r = root.region ? 8 * u : b.w / 2
      var i
      if (st.frame === "brackets") {
        roundRect(ctx, b.x, b.y, b.w, b.h, r)
        ctx.fillStyle = root.alpha(root.tone, 0.1)
        ctx.fill()
        var L = Math.min(18 * u, b.w / 3, b.h / 2.2)
        ctx.beginPath()
        corner(ctx, b.x, b.y, L, r, 1, 1)
        corner(ctx, b.x + b.w, b.y, L, r, -1, 1)
        corner(ctx, b.x, b.y + b.h, L, r, 1, -1)
        corner(ctx, b.x + b.w, b.y + b.h, L, r, -1, -1)
        haloStroke(ctx, 3.5 * u, root.tone)
      } else if (st.frame === "scope") {
        // Owl: a sighting ring with four ticks.
        var R = root.region ? 0 : b.w / 2 + 2 * u
        if (root.region) roundRect(ctx, b.x, b.y, b.w, b.h, 10 * u)
        else { ctx.beginPath(); ctx.arc(cx, cy, R, 0, Math.PI * 2) }
        ctx.fillStyle = root.alpha(root.tone, 0.08)
        ctx.fill()
        haloStroke(ctx, 2 * u, root.tone)
        var t = 9 * u
        ctx.beginPath()
        var hw = root.region ? b.w / 2 : R, hh = root.region ? b.h / 2 : R
        ctx.moveTo(cx, cy - hh - t * 0.6); ctx.lineTo(cx, cy - hh + t * 0.6)
        ctx.moveTo(cx, cy + hh - t * 0.6); ctx.lineTo(cx, cy + hh + t * 0.6)
        ctx.moveTo(cx - hw - t * 0.6, cy); ctx.lineTo(cx - hw + t * 0.6, cy)
        ctx.moveTo(cx + hw - t * 0.6, cy); ctx.lineTo(cx + hw + t * 0.6, cy)
        haloStroke(ctx, 2.5 * u, root.tone)
        if (!root.region) dot(ctx, cx, cy, 2.2 * u, root.tone)
      } else if (st.frame === "square") {
        // Terminal: [ selection ] brackets with square ends.
        ctx.lineCap = "square"
        ctx.lineJoin = "miter"
        ctx.fillStyle = root.alpha(root.tone, 0.1)
        ctx.fillRect(b.x, b.y, b.w, b.h)
        var k = Math.min(10 * u, b.w / 4)
        ctx.beginPath()
        ctx.moveTo(b.x + k, b.y); ctx.lineTo(b.x, b.y); ctx.lineTo(b.x, b.y + b.h); ctx.lineTo(b.x + k, b.y + b.h)
        ctx.moveTo(b.x + b.w - k, b.y); ctx.lineTo(b.x + b.w, b.y); ctx.lineTo(b.x + b.w, b.y + b.h); ctx.lineTo(b.x + b.w - k, b.y + b.h)
        haloStroke(ctx, 2.5 * u, root.tone)
      } else if (st.frame === "double") {
        // Butler: a fine double rule with a little diamond on top, like a calling card.
        var g = 4 * u
        ctx.beginPath()
        ctx.rect(b.x, b.y, b.w, b.h)
        haloStroke(ctx, 1.5 * u, root.tone)
        ctx.beginPath()
        ctx.rect(b.x - g, b.y - g, b.w + 2 * g, b.h + 2 * g)
        haloStroke(ctx, 1 * u, root.alpha(root.tone, 0.8))
        var dm = 5 * u
        ctx.beginPath()
        ctx.moveTo(cx, b.y - g - dm); ctx.lineTo(cx + dm, b.y - g); ctx.lineTo(cx, b.y - g + dm); ctx.lineTo(cx - dm, b.y - g)
        ctx.closePath()
        ctx.lineWidth = 2.5 * u
        ctx.strokeStyle = root.halo
        ctx.stroke()
        ctx.fillStyle = root.tone
        ctx.fill()
      } else if (st.frame === "scribble") {
        // Sticky: circles the target with a marker, a bit more than once round.
        var rx = b.w / 2 + 8 * u + b.h * 0.3, ry = b.h / 2 * 1.25 + 6 * u
        var turns = 1.12 * a
        var steps = Math.max(2, Math.round(64 * turns))
        ctx.beginPath()
        for (i = 0; i <= steps; i++) {
          var th = -Math.PI * 0.6 + Math.PI * 2 * turns * i / steps
          var wob = 1 + 0.035 * Pointer.wobble(i, 1.7) + 0.04 * i / 64
          var x = cx + Math.cos(th) * rx * wob
          var y = cy + Math.sin(th) * ry * wob
          if (i === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y)
        }
        haloStroke(ctx, 4.5 * u, root.alpha(root.tone, 0.92))
      } else if (st.frame === "ears") {
        // Cat: the frame grows two pointed ears.
        roundRect(ctx, b.x, b.y, b.w, b.h, r)
        ctx.fillStyle = root.alpha(root.tone, 0.1)
        ctx.fill()
        haloStroke(ctx, 2.5 * u, root.tone)
        var ew = Math.min(14 * u, b.w / 5), eh = ew * 0.95
        var ex = [b.x + Math.max(r, b.w * 0.18), b.x + b.w - Math.max(r, b.w * 0.18) - ew]
        for (i = 0; i < 2; i++) {
          ctx.beginPath()
          ctx.moveTo(ex[i], b.y)
          ctx.lineTo(ex[i] + (i === 0 ? ew * 0.25 : ew * 0.75), b.y - eh)
          ctx.lineTo(ex[i] + ew, b.y)
          ctx.closePath()
          ctx.lineWidth = 2.5 * u + 3 * u
          ctx.strokeStyle = root.halo
          ctx.stroke()
          ctx.fillStyle = root.tone
          ctx.fill()
        }
      } else if (st.frame === "rounded") {
        // Dog: a friendly thick ring with a paw on its corner.
        roundRect(ctx, b.x, b.y, b.w, b.h, root.region ? 12 * u : r)
        ctx.fillStyle = root.alpha(root.tone, 0.1)
        ctx.fill()
        haloStroke(ctx, 3.5 * u, root.tone)
        drawPaw(ctx, b.x + b.w - 1 * u, b.y - 1 * u, 0.5, 1.05 * u, root.tone, 1)
      } else if (st.frame === "glow") {
        // Ghost: a soft glowing outline.
        roundRect(ctx, b.x, b.y, b.w, b.h, root.region ? 14 * u : r)
        ctx.shadowColor = root.tone
        ctx.shadowBlur = 18 * u
        ctx.fillStyle = root.alpha(root.tone, 0.12)
        ctx.fill()
        ctx.lineWidth = 2.5 * u
        ctx.strokeStyle = root.alpha(root.tone, 0.95)
        ctx.stroke()
        ctx.shadowBlur = 0
      }
      ctx.restore()
    }

    // One corner bracket: from (x, y) along both edges by L, rounded by r.
    function corner(ctx, x, y, L, r, sx, sy) {
      ctx.moveTo(x, y + sy * L)
      ctx.lineTo(x, y + sy * r)
      ctx.arcTo(x, y, x + sx * r, y, r)
      ctx.lineTo(x + sx * L, y)
    }

    // A click leaves one ripple spreading out from the target.
    function drawRipple(ctx, st, b, p) {
      var u = root.u
      var cx = b.x + b.w / 2, cy = b.y + b.h / 2
      ctx.save()
      if (st.ripple === "paw") {
        var pop = p < 0.35 ? p / 0.35 : 1
        drawPaw(ctx, cx, cy, -0.3, 1.2 * u * (st.paw || 1) * (0.6 + 0.6 * pop - 0.2 * Math.max(0, pop - 0.8)), root.tone, 1)
        ctx.globalAlpha = 1 - p
        ctx.beginPath()
        ctx.arc(cx, cy, 10 * u + 26 * u * p, 0, Math.PI * 2)
        ctx.lineWidth = 2.5 * u
        ctx.strokeStyle = root.tone
        ctx.stroke()
      } else {
        for (var i = 0; i < 2; i++) {
          var q = Math.max(0, Math.min(1, (p - i * 0.18) / 0.82))
          if (q <= 0) continue
          var grow = 6 * u + 30 * u * q
          ctx.globalAlpha = (1 - q) * 0.9
          if (st.ripple === "square") {
            ctx.beginPath()
            ctx.rect(b.x - grow, b.y - grow, b.w + 2 * grow, b.h + 2 * grow)
          } else if (root.region) {
            roundRect(ctx, b.x - grow, b.y - grow, b.w + 2 * grow, b.h + 2 * grow, 10 * u + grow)
          } else {
            ctx.beginPath()
            ctx.arc(cx, cy, b.w / 2 + grow, 0, Math.PI * 2)
          }
          ctx.lineWidth = 3 * u * (1 - q * 0.5)
          ctx.strokeStyle = root.tone
          ctx.stroke()
        }
      }
      ctx.restore()
    }

    // A cursor move: a small target ring where the pointer went.
    function drawSpot(ctx) {
      var u = root.u
      ctx.save()
      ctx.globalAlpha = root.arrive
      ctx.beginPath()
      ctx.arc(root.tx, root.ty, 12 * u, 0, Math.PI * 2)
      haloStroke(ctx, 2.5 * u, root.tone)
      dot(ctx, root.tx, root.ty, 2.5 * u, root.tone)
      ctx.restore()
    }
  }

  // ---- Typing: a caret blinks at the start of the field ----
  Rectangle {
    id: caret
    objectName: "omiPointerCaret"
    visible: root.action === "type" && root.region && root.arrive > 0.9
    x: root.box.x + root.pad + 4 * root.u
    width: Math.max(2, 2.5 * root.u)
    height: Math.max(12 * root.u, root.box.h - 2 * root.pad - 8 * root.u)
    y: root.box.y + (root.box.h - height) / 2
    radius: width / 2
    color: root.tone
    border.width: 1
    border.color: root.halo

    SequentialAnimation on opacity {
      running: caret.visible && root.animate
      loops: Animation.Infinite
      onStopped: caret.opacity = 1
      PauseAnimation { duration: 480 }
      NumberAnimation { to: 0.1; duration: 60 }
      PauseAnimation { duration: 420 }
      NumberAnimation { to: 1; duration: 60 }
    }
  }

  // ---- Scrolling: chevrons nudge in the scroll direction a few times ----
  Canvas {
    id: chevrons
    objectName: "omiPointerScroll"
    visible: root.action === "scroll" && root.arrive > 0.5
    width: 28 * root.u
    height: 40 * root.u
    x: root.tx - width / 2
    y: root.ty - height / 2 + nudge * (root.target && root.target.dy > 0 ? -1 : 1)
    property real nudge: 0
    onVisibleChanged: requestPaint()
    onWidthChanged: requestPaint()

    onPaint: {
      var ctx = getContext("2d")
      ctx.reset()
      var down = !(root.target && root.target.dy > 0)
      var u = root.u
      ctx.lineCap = "round"
      ctx.lineJoin = "round"
      for (var i = 0; i < 2; i++) {
        var y = (down ? 12 + i * 11 : 28 - i * 11) * u
        var d = down ? 7 * u : -7 * u
        ctx.beginPath()
        ctx.moveTo(5 * u, y - d / 2)
        ctx.lineTo(width / 2, y + d / 2)
        ctx.lineTo(width - 5 * u, y - d / 2)
        ctx.globalAlpha = i === 0 ? 0.6 : 1
        ctx.lineWidth = 7 * u
        ctx.strokeStyle = root.halo
        ctx.stroke()
        ctx.lineWidth = 3.5 * u
        ctx.strokeStyle = root.tone
        ctx.stroke()
      }
    }

    SequentialAnimation on nudge {
      running: chevrons.visible && root.animate
      loops: 3
      onStopped: chevrons.nudge = 0
      NumberAnimation { from: -4; to: 6; duration: 300; easing.type: Easing.OutCubic }
      NumberAnimation { to: -4; duration: 260; easing.type: Easing.InOutSine }
    }
  }

  // ---- Label chip by the target ----
  Item {
    id: chip
    objectName: "omiPointerLabel"
    readonly property string text: {
      if (!root.target || root.target.label === "" || !root.strings) return ""
      if (root.action === "type") return root.strings.t("pointer.typing").arg(root.target.label)
      if (root.action === "click") return root.strings.t("pointer.clicking").arg(root.target.label)
      return root.target.label
    }
    readonly property string kind: root.style.chip
    visible: text !== "" && root.arrive > 0
    opacity: Math.min(1, root.arrive * 1.5)
    width: Math.min(360 * root.u, label.implicitWidth + 2 * padX)
    height: label.implicitHeight + 2 * padY
    readonly property real padX: (kind === "pill" || kind === "soft" ? 12 : 10) * root.u
    readonly property real padY: (kind === "note" ? 8 : 6) * root.u
    readonly property real gap: 10 * root.u + (root.style.frame === "scribble" ? root.box.h * 0.2 + 6 * root.u : 0)
    // Below the target when there is room, else above; never off the screen.
    readonly property bool below: root.box.y + root.box.h + gap + height < root.screenH - 8
    x: Math.max(8, Math.min(root.screenW - width - 8, root.tx - width / 2))
    y: below ? root.box.y + root.box.h + gap : Math.max(8, root.box.y - gap - height)
    rotation: kind === "note" ? -2.5 : 0

    // Paper shadow under Sticky's note.
    Rectangle {
      visible: chip.kind === "note"
      anchors.fill: parent
      anchors.topMargin: 3 * root.u
      anchors.leftMargin: 2 * root.u
      anchors.bottomMargin: -3 * root.u
      anchors.rightMargin: -2 * root.u
      color: root.alpha(Qt.rgba(0, 0, 0, 1), 0.25)
    }

    Rectangle {
      id: plate
      anchors.fill: parent
      radius: chip.kind === "pill" || chip.kind === "soft" ? height / 2 : chip.kind === "note" || chip.kind === "mono" ? 0 : 6 * root.u
      color: {
        if (chip.kind === "pill") return root.tone
        if (chip.kind === "note") return root.warm
        if (chip.kind === "soft") return root.alpha(root.tone, 0.9)
        return root.alpha(root.solidBackground, 0.94)
      }
      border.width: chip.kind === "pill" || chip.kind === "note" || chip.kind === "soft" ? Math.max(1, 1.5 * root.u) : Math.max(1, 1.5 * root.u)
      border.color: chip.kind === "pill" || chip.kind === "note" || chip.kind === "soft" ? root.halo : root.tone

      // Butler's card has a second, inner rule.
      Rectangle {
        visible: chip.kind === "card"
        anchors.fill: parent
        anchors.margins: 3 * root.u
        radius: 3 * root.u
        color: "transparent"
        border.width: 1
        border.color: root.alpha(root.tone, 0.6)
      }
    }

    Text {
      id: label
      anchors.centerIn: parent
      width: Math.min(implicitWidth, 360 * root.u - 2 * chip.padX)
      textFormat: Text.PlainText
      text: chip.kind === "mono" ? "> " + chip.text + " \u2588" : chip.text
      elide: Text.ElideRight
      maximumLineCount: 1
      color: {
        if (chip.kind === "pill" || chip.kind === "soft") return root.onTone
        if (chip.kind === "note") return root.luminance(root.warm) > 0.4 ? root.mix(root.warm, Qt.rgba(0, 0, 0, 1), 0.84) : "white"
        if (chip.kind === "mono" || chip.kind === "card") return root.tone
        return root.foreground
      }
      font.family: chip.kind === "mono" ? "monospace" : chip.kind === "serif" || chip.kind === "card" ? "serif" : Style.font.family
      font.italic: chip.kind === "serif"
      font.capitalization: chip.kind === "card" ? Font.SmallCaps : Font.MixedCase
      font.letterSpacing: chip.kind === "card" ? 0.6 : 0
      font.pixelSize: Math.round((chip.kind === "note" ? 15 : 14) * root.u)
      font.weight: chip.kind === "pill" || chip.kind === "note" ? Font.DemiBold : Font.Medium
    }
  }
}
