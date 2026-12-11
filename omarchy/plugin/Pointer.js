.pragma library

// How each mascot look points at things on screen, and the path geometry the
// pointer (ScreenPointer.qml) draws. Every look gets its own trail from Omi to the
// target, its own tip, frame around the target, click mark and label chip, so a
// pointer reads as "the owl" or "the terminal" at a glance.
//
//   trail   arc | dots | elbow | line | marker | paws | wisp
//   tip     arrow | dot | chevron | diamond | scrawl | none
//   frame   brackets | scope | square | double | scribble | ears | rounded | glow
//   chip    pill | serif | mono | card | note | soft
//   tone    which theme colour the pointer takes (see ScreenPointer.toneColor)
//   ripple  ring | square | paw   (the mark a click leaves)
//   bend    how far the trail bows away from a straight line, share of its length
var styles = {
  omi:      { trail: "arc",    tip: "arrow",   frame: "brackets", chip: "pill",  tone: "accent", ripple: "ring",   bend: 0.2 },
  owl:      { trail: "dots",   tip: "dot",     frame: "scope",    chip: "serif", tone: "amber",  ripple: "ring",   bend: 0.34 },
  terminal: { trail: "elbow",  tip: "chevron", frame: "square",   chip: "mono",  tone: "accent", ripple: "square", bend: 0 },
  butler:   { trail: "line",   tip: "diamond", frame: "double",   chip: "card",  tone: "warm",   ripple: "ring",   bend: 0.12 },
  sticky:   { trail: "marker", tip: "scrawl",  frame: "scribble", chip: "note",  tone: "warm",   ripple: "ring",   bend: 0.24 },
  cat:      { trail: "paws",   tip: "none",    frame: "ears",     chip: "pill",  tone: "pink",   ripple: "paw",    bend: 0.16, paw: 1, stride: 28, spread: 5 },
  dog:      { trail: "paws",   tip: "none",    frame: "rounded",  chip: "pill",  tone: "fur",    ripple: "paw",    bend: 0.28, paw: 1.25, stride: 36, spread: 8 },
  ghost:    { trail: "wisp",   tip: "none",    frame: "glow",     chip: "soft",  tone: "pale",   ripple: "ring",   bend: 0.3 }
}

function styleFor(persona) {
  return styles[persona] || styles.omi
}

// Repeatable wobble in -1..1 (a hand-drawn line must not shimmer between frames).
function wobble(i, seed) {
  return Math.sin(i * 1.7 + seed) * 0.6 + Math.sin(i * 0.63 + seed * 2.3) * 0.4
}

// Where a trail from (sx, sy) meets the box around a target: its edge plus a gap.
function edgePoint(sx, sy, box, gap) {
  var cx = box.x + box.w / 2
  var cy = box.y + box.h / 2
  var dx = sx - cx
  var dy = sy - cy
  var hw = box.w / 2 + gap
  var hh = box.h / 2 + gap
  if (Math.abs(dx) < 0.001 && Math.abs(dy) < 0.001) return { x: cx, y: cy }
  var t = Math.min(Math.abs(dx) > 0.001 ? hw / Math.abs(dx) : 1e9, Math.abs(dy) > 0.001 ? hh / Math.abs(dy) : 1e9)
  t = Math.min(t, 1)
  return { x: cx + dx * t, y: cy + dy * t }
}

// The control point that bows a trail upward (away from the bottom of the screen,
// where Omi sits) by `bend` of its length.
function bowPoint(s, e, bend) {
  var mx = (s.x + e.x) / 2
  var my = (s.y + e.y) / 2
  var dx = e.x - s.x
  var dy = e.y - s.y
  var len = Math.sqrt(dx * dx + dy * dy)
  if (len < 1) return { x: mx, y: my }
  var px = -dy / len
  var py = dx / len
  if (py > 0 || (Math.abs(py) < 0.001 && px > 0)) { px = -px; py = -py }
  return { x: mx + px * len * bend, y: my + py * len * bend }
}

// A trail as a list of points from Omi (s) to the target (e).
function trailPoints(style, s, e, box) {
  var pts = []
  var i
  if (style.trail === "elbow") {
    // Up (or down) to the target's height, then across into its side, round corner.
    var r = Math.min(14, Math.abs(e.x - s.x) / 2, Math.abs(e.y - s.y) / 2)
    var sx = e.x > s.x ? 1 : -1
    var sy = e.y > s.y ? 1 : -1
    pts.push({ x: s.x, y: s.y })
    pts.push({ x: s.x, y: e.y - sy * r })
    for (i = 1; i <= 6; i++) {
      var a = (Math.PI / 2) * i / 6
      pts.push({ x: s.x + sx * r * (1 - Math.cos(a)), y: e.y - sy * r * (1 - Math.sin(a)) })
    }
    pts.push({ x: e.x, y: e.y })
    return pts
  }
  var c = bowPoint(s, e, style.bend || 0)
  var n = 48
  for (i = 0; i <= n; i++) {
    var t = i / n
    var u = 1 - t
    pts.push({ x: u * u * s.x + 2 * u * t * c.x + t * t * e.x, y: u * u * s.y + 2 * u * t * c.y + t * t * e.y })
  }
  if (style.trail === "marker") {
    // A felt-tip line: slightly unsteady, steadier near both ends.
    for (i = 1; i < pts.length - 1; i++) {
      var p0 = pts[i - 1], p1 = pts[i + 1]
      var ddx = p1.x - p0.x, ddy = p1.y - p0.y
      var l = Math.max(0.001, Math.sqrt(ddx * ddx + ddy * ddy))
      var k = Math.sin(Math.PI * i / n) * 2.6 * wobble(i, 3.1)
      pts[i] = { x: pts[i].x - ddy / l * k, y: pts[i].y + ddx / l * k }
    }
  }
  return pts
}

// Running length along a list of points.
function lengths(pts) {
  var out = [0]
  for (var i = 1; i < pts.length; i++) {
    var dx = pts[i].x - pts[i - 1].x
    var dy = pts[i].y - pts[i - 1].y
    out.push(out[i - 1] + Math.sqrt(dx * dx + dy * dy))
  }
  return out
}

// The point and heading at distance d along the trail.
function at(pts, lens, d) {
  var total = lens[lens.length - 1]
  d = Math.max(0, Math.min(total, d))
  for (var i = 1; i < pts.length; i++) {
    if (lens[i] >= d || i === pts.length - 1) {
      var seg = Math.max(0.0001, lens[i] - lens[i - 1])
      var t = (d - lens[i - 1]) / seg
      var dx = pts[i].x - pts[i - 1].x
      var dy = pts[i].y - pts[i - 1].y
      return { x: pts[i - 1].x + dx * t, y: pts[i - 1].y + dy * t, angle: Math.atan2(dy, dx) }
    }
  }
  return { x: pts[0].x, y: pts[0].y, angle: 0 }
}

// The first `share` (0..1) of the trail, as points.
function cut(pts, lens, share) {
  var total = lens[lens.length - 1]
  var d = total * Math.max(0, Math.min(1, share))
  var out = [pts[0]]
  for (var i = 1; i < pts.length; i++) {
    if (lens[i] < d) {
      out.push(pts[i])
    } else {
      var p = at(pts, lens, d)
      out.push({ x: p.x, y: p.y })
      break
    }
  }
  return out
}
