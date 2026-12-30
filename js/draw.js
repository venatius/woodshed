// Everything drawn: tab, chord boxes, strum arrows, the neck and the timeline.
const NS = 'http://www.w3.org/2000/svg'
export function el(tag, attrs = {}, ...kids) {
  const e = document.createElementNS(NS, tag)
  for (const k in attrs) if (attrs[k] !== undefined && attrs[k] !== null) e.setAttribute(k, attrs[k])
  for (const c of kids) if (c != null) e.append(c)
  return e
}
import {shorten, UNSURE, FAIR} from './strum.js'
export {UNSURE, FAIR}
const pen = document.createElement('canvas').getContext('2d')
const wide = (t, px) => { pen.font = `400 ${px}px Instrument, sans-serif`; return pen.measureText(t).width }

export function barIndex(bars, t) {
  let lo = 0, hi = bars.length - 1
  while (lo < hi) { const m = (lo + hi + 1) >> 1; if (bars[m].start <= t + 1e-4) lo = m; else hi = m - 1 }
  return lo
}
export function barFrac(bar, t) {
  const e = [...bar.beats, bar.end]
  let k = 0
  while (k < bar.beats.length - 1 && e[k + 1] <= t) k++
  return Math.max(0, Math.min(1, (k + (t - e[k]) / Math.max(1e-3, e[k + 1] - e[k])) / bar.beats.length))
}

const LEFT = 30, GAP = 21
export function systems(song, notes, opt) {
  // Returns [{svg, first, last, x(t), place(t)}]
  const out = [], W = opt.width, per = opt.per, strokes = opt.strokes
  const byBar = song.bars.map(() => [])
  for (const n of notes) byBar[n.bar]?.push(n)
  const strokeBy = song.bars.map(() => [])
  if (strokes) for (const s of strokes) strokeBy[s.bar]?.push(s)
  const starts = new Map(song.sections.map(s => [s.first, s]))
  let i = 0
  while (i < song.bars.length) {
    let end = Math.min(i + per, song.bars.length)
    for (let k = i + 1; k < end; k++) if (starts.has(k)) { end = k; break }
    out.push(system(song, byBar, strokeBy, i, end - 1, W, per, starts.get(i), opt))
    i = end
  }
  return out
}

/** A few bars on lines of their own, for the home page. */
export function excerpt(song, notes, first, last, W, per) {
  const byBar = song.bars.map(() => []), out = []
  for (const n of notes) byBar[n.bar]?.push(n)
  for (let k = first; k <= last; k += per) { const s = system(song, byBar, [], k, Math.min(last, k + per - 1), W, per, null, {showConf: true}); s.fill(); out.push(s) }
  return out
}

function system(song, byBar, strokeBy, first, last, W, per, sect, opt) {
  const words = []
  for (const l of song.lyrics) for (const w of l.words) if (w.t >= song.bars[first].start - 0.02 && w.t < song.bars[last].end - 0.02) words.push(w)
  const top = (sect ? 34 : 6) + 32, yS = s => top + (5 - s) * GAP, bot = yS(0)
  const hasStroke = opt.strokes && strokeBy.slice(first, last + 1).some(b => b.length)
  const yStroke = bot + 14, yLyr = bot + (hasStroke ? 58 : 34)
  const H = (words.length ? yLyr + 14 : bot + (hasStroke ? 48 : 30)) + 8
  const bw = (W - LEFT - 6) / per
  const svg = el('svg', {class: 'sys', viewBox: `0 0 ${W} ${H}`, height: H, 'data-first': first})
  const x0 = b => LEFT + (b - first) * bw, PAD = 16
  const xb = (b, f) => x0(b) + PAD + f * (bw - PAD - 4)
  const x = t => { const b = Math.max(first, Math.min(last, barIndex(song.bars, t))); return xb(b, barFrac(song.bars[b], t)) }
  const right = x0(last + 1)
  const cur = el('line', {class: 'cur', y1: top - 6, y2: bot + 6, x1: 0, x2: 0}), bars = [], strokesOn = [], names = [], nodes = [], ws = []
  let done = false
  // A long song has thousands of notes, so each line is drawn when it is about to be seen.
  const fill = () => { if (!done) { done = true; paint() } }
  function paint() {
  if (sect) {
    const g = el('text', {x: LEFT, y: 22, class: 'sect', 'data-sect': sect.first}, sect.label)
    svg.append(g, el('text', {x: LEFT + 12 + sect.label.length * 9.5, y: 22, class: 'sub'}, ''))
  }
  for (let k = first; k <= last; k++) {
    if (opt.loop && song.bars[k].start >= opt.loop[0] - 0.02 && song.bars[k].end <= opt.loop[1] + 0.02)
      svg.append(el('rect', {class: 'loop', x: x0(k), y: top - 28, width: bw, height: bot - top + 40}))
    bars.push(svg.appendChild(el('rect', {class: 'nowbar', x: x0(k), y: top - 28, width: bw, height: bot - top + 40, rx: 6})))
    svg.append(el('rect', {class: 'hit', x: x0(k), y: top - 12, width: bw, height: bot - top + 24, 'data-bar': k}))
  }
  for (let s = 0; s < 6; s++) svg.append(el('line', {class: 'staff', x1: LEFT, x2: right, y1: yS(s), y2: yS(s)}))
  song.tuning.strings.forEach((m, s) => svg.append(el('text', {class: 'barno', x: 10, y: yS(s) + 4}, 'C C# D Eb E F F# G Ab A Bb B'.split(' ')[m % 12])))
  for (let k = first; k <= last + 1; k++) {
    svg.append(el('line', {class: 'barline', x1: x0(k), x2: x0(k), y1: yS(5), y2: yS(0)}))
    if (k <= last) {
      svg.append(el('text', {class: 'barno', x: x0(k) - 4, y: top - 10, 'text-anchor': 'end'}, k + 1))
      const c = opt.showConf ? song.bar_conf[k] : null
      if (c !== null && c < UNSURE) {
        let d = `M${x0(k) + 6} ${bot + 11}`
        for (let q = 0; q < Math.floor((bw - 14) / 12); q++) d += `q3 ${q % 2 ? 3 : -3} 6 0t6 0`
        svg.append(el('path', {class: 'pencil', d}, el('title', {}, 'The app is unsure about this bar')))
      }
    }
  }
  for (const c of song.chords) {
    const a = Math.max(c.start, song.bars[first].start)
    if (!c.name || a >= song.bars[last].end - 0.05 || c.end <= song.bars[first].start + 0.05) continue
    if (a > c.start + 0.05 && first !== 0 && !sect) continue
    names.push({c, e: svg.appendChild(el('text', {class: 'chord', x: Math.max(x(a + 0.001) - 6, LEFT + 18), y: top - 14, 'data-chord': c.start.toFixed(2)}, opt.concert ? c.name : c.played))})
  }
  for (let k = first; k <= last; k++) {
    const slots = song.bars[k].beats.length * song.sub, dx = (bw - PAD - 4) / slots, tight = dx < 25, fs = tight ? Math.max(11, dx * .82) : 18, seen = new Map()
    const list = [...byBar[k]].sort((a, b) => a.t - b.t)
    for (const n of list) {
      const key = n.slot + ':' + n.string
      if (seen.has(key)) { if (seen.get(key).conf >= n.conf) continue; seen.get(key).drop = true }
      seen.set(key, n); n.drop = false
    }
    let vis = list.filter(n => !n.drop && seen.get(n.slot + ':' + n.string) === n)
    if (opt.short) {
      const s = shorten(vis, t => song.chords.findIndex(c => t >= c.start - .05 && t < c.end - .05)), wide = opt.open?.has(k)
      if (s.marks.length && wide) svg.append(el('text', {class: 'fold', 'data-fold': k, x: x0(k + 1) - 8, y: top - 14, 'text-anchor': 'end'}, 'Shorten'))
      if (!wide) {
        vis = s.notes
        for (const m of s.marks) {
          const mx = xb(k, m.slot / slots), g = el('g', {class: 'beat', 'data-fold': k}, el('title', {}, 'Same chord again. Click for every note in this bar'),
            el('rect', {x: mx - Math.max(5, dx / 2), y: yS(m.hi) - 6, width: Math.max(10, dx), height: yS(m.lo) - yS(m.hi) + 12}), el('line', {x1: mx, x2: mx, y1: yS(m.hi) - 4, y2: yS(m.lo) + 4}))
          svg.append(g); nodes.push({n: {t: m.t, off: m.off}, g})
        }
      }
    }
    vis.forEach(n => { n.x = xb(k, n.slot / slots) })
    for (const n of vis) {
      const y = yS(n.string), unsure = n.conf < UNSURE && !n.fixed, fair = !unsure && n.conf < FAIR && !n.fixed
      const slim = unsure && tight && dx >= (String(n.fret).length * .56 + .66) * 11 + 1      // brackets still fit, a little smaller
      const label = n.tech === 'mute' && n.conf < 0.4 ? 'x' : unsure && (!tight || slim) ? `(${n.fret})` : String(n.fret)
      const snug = !tight && label.length * 10.5 + 5 > dx && vis.some(m => m !== n && m.string === n.string && Math.abs(m.x - n.x) < dx * 1.5)      // (16) beside another note
      const crowd = tight && !slim && label.length > 1 && vis.some(m => m !== n && m.string === n.string && Math.abs(m.x - n.x) < dx * 1.5)      // 10 10 must not read as 1010
      const size = slim ? 11 : crowd ? Math.max(9, Math.min(fs, (dx - 5) / label.length / .56)) : snug ? Math.max(11, (dx - 3) / label.length / .56) : fs, w = tight || snug ? Math.min(dx - 1, label.length * size * .56 + 3) : label.length * 10.5 + 5
      const g = el('g', {class: 'n' + (unsure ? ' unsure' : fair ? ' fair' : n.role === 'chord' ? ' chd' : '') + (n.fixed ? ' fixed' : ''), 'data-id': n.id, 'data-fold': n.grip ? k : null},
        el('rect', {x: n.x - w / 2, y: y - 10, width: w, height: 20, rx: 4}), el('text', {x: n.x, y: y + size * .34, style: tight || snug ? `font-size:${Math.min(18, size)}px` : null}, label))
      if (n.tech === 'bend') g.append(el('path', {class: 'mark', d: `M${n.x + w / 2} ${y - 2}q9 -1 10 -15m-3.5 4l3.5 -5l3.5 5`}), el('text', {class: 'tech', x: n.x + w / 2 + 11, y: y - 20, style: 'font-size:12px;font-weight:400'}, {1: '½', 2: 'full'}[n.bend] || '1½'))
      if (n.tech === 'vibrato') g.append(el('path', {class: 'mark', d: `M${n.x + w / 2 + 2} ${y - 7}q3 -5 6 0t6 0t6 0`}))
      if (n.tech === 'mute') g.append(el('text', {class: 'tech', x: n.x, y: bot + 24, style: 'font-size:11px;font-weight:400'}, 'P.M.'))
      svg.append(g); nodes.push({n, g})
      if (n.tech === 'slide' || n.tech === 'hammer' || n.tech === 'pull') {
        const p = vis.filter(m => m.string === n.string && m.t < n.t).pop()
        if (p && p.fret !== n.fret && n.x - p.x > 14 && n.t - p.t < 1.2 && n.x - p.x < bw * .3) {
          const a = p.x + 11, b = n.x - 11
          if (n.tech === 'slide') svg.append(el('path', {class: 'mark', d: `M${a} ${y + (n.fret > p.fret ? 5 : -5)}L${b} ${y + (n.fret > p.fret ? -5 : 5)}`}))
          else svg.append(el('path', {class: 'mark', d: `M${a} ${y - 8}Q${(a + b) / 2} ${y - 17} ${b} ${y - 8}`}), el('text', {class: 'tech', x: (a + b) / 2, y: y - 14, style: 'font-size:11px'}, n.tech === 'hammer' ? 'H' : 'P'))
        }
      }
    }
    if (hasStroke) {
      const used = new Set()
      for (const s of strokeBy[k]) {
        if (used.has(s.slot)) continue
        used.add(s.slot)
        const one = s.kind !== 'strum', e = arrow(xb(k, s.slot / slots), yStroke + (one ? 6 : 0), one ? 10 : 22, s.dir, !s.sure, one)
        svg.append(e); strokesOn.push({t: s.t, e})
      }
    }
  }
  let lx = -99
  // Shrink the lyrics on narrow lines instead of letting words run off the end.
  const lf = Math.max(12, Math.min(18, (right - LEFT) / (words.reduce((q, w) => q + wide(w.w, 100) / 100 + .36, 0) + 1)))
  // Words sit under their moment, pushed along when crowded, and pulled back when they would run off the end.
  const ww = words.map(w => wide(w.w, lf)), xs = [], sp = lf * .34
  words.forEach((w, q) => { xs[q] = Math.max(x(w.t) - 4, lx); lx = xs[q] + ww[q] + sp })
  for (let q = words.length - 1, edge = right + 4; q >= 0; q--) { xs[q] = Math.min(xs[q], edge - ww[q]); edge = xs[q] - sp }
  words.forEach((w, q) => {
    const xx = xs[q]
    const e = el('text', {class: 'lyr', x: xx, y: yLyr, style: `font-size:${lf}px`}, w.w)
    svg.append(e); ws.push({w, e, end: words[q + 1]?.t ?? w.t + 1.2})
  })
  svg.append(cur)
  }
  return {fill, svg, first, last, x, cur, bars, names, strokes: strokesOn, nodes, words: ws, yS, top, start: song.bars[first].start, end: song.bars[last].end, H}
}

export function arrow(x, y, h, dir, guess, one) {
  // Down strums go from the low strings to the high ones, which points up on a tab page. Players read
  // the arrow as hand movement, so down is down.
  if (one) {                                          // single notes use the usual pick marks: a bridge for down, a V for up
    const d = dir === 'D' ? `M${x - 4} ${y + h}v${-h + 1}h8v${h - 1}` : `M${x - 4} ${y}l4 ${h}l4 ${-h}`
    return el('path', {class: 'arrow one' + (guess ? ' guess' : ''), d}, el('title', {}, (dir === 'D' ? 'Pick down' : 'Pick up') + (guess ? ', suggested from the rhythm' : ', heard')))
  }
  const d = dir === 'D' ? `M${x} ${y}v${h}m-4.5 -5.5l4.5 5.5l4.5 -5.5` : `M${x} ${y + h}v${-h}m-4.5 5.5l4.5 -5.5l4.5 5.5`
  return el('path', {class: 'arrow' + (guess ? ' guess' : ''), d}, el('title', {}, (dir === 'D' ? 'Down strum' : 'Up strum') + (guess ? ', suggested from the rhythm' : ', heard')))
}

export function chordBox(sh, small) {
  const W = 120, X0 = 18, Y0 = 26, SX = 17, SY = 20
  const svg = el('svg', {class: 'dia', viewBox: `0 0 ${W} ${small ? 112 : 128}`, role: 'img', 'aria-label': sh ? 'Frets low to high: ' + sh.frets.map(f => f ?? 'x').join(' ') : 'No chord'})
  if (!sh) return svg
  const X = s => X0 + s * SX
  for (let f = 0; f <= 4; f++) svg.append(el('line', {x1: X(0), x2: X(5), y1: Y0 + f * SY, y2: Y0 + f * SY, class: f === 0 && sh.base === 1 ? 'nut' : ''}))
  for (let s = 0; s < 6; s++) svg.append(el('line', {x1: X(s), x2: X(s), y1: Y0, y2: Y0 + 4 * SY}))
  if (sh.base > 1) svg.append(el('text', {x: 7, y: Y0 + 14}, sh.base))
  sh.frets.forEach((f, s) => {
    if (f === null) svg.append(el('text', {x: X(s), y: Y0 - 8}, '×'))
    else if (f === 0) svg.append(el('circle', {cx: X(s), cy: Y0 - 12, r: 4, fill: 'none', stroke: 'var(--ink2)'}))
  })
  if (sh.barre) {
    const on = sh.fingers.map((g, s) => g === 1 ? s : -1).filter(s => s >= 0)
    if (on.length > 1) svg.append(el('rect', {x: X(on[0]) - 7, y: Y0 + (sh.barre - sh.base + .5) * SY - 7, width: X(on.at(-1)) - X(on[0]) + 14, height: 14, rx: 7, class: 'f'}))
  }
  sh.frets.forEach((f, s) => {
    if (!f) return
    const y = Y0 + (f - sh.base + .5) * SY
    svg.append(el('circle', {class: 'f', cx: X(s), cy: y, r: 7.5}))
    if (sh.fingers[s]) svg.append(el('text', {class: 'fg', x: X(s), y: y + 4.5, style: 'font-size:12px'}, sh.fingers[s]))
  })
  return svg
}

// One bar of the picking hand: arrows for strums, dots on the strings for picked notes, lit as they are played.
export function handBar(song, strokes, k) {
  const bar = song.bars[k], sub = song.sub, n = bar.beats.length * sub, W = 248, TOP = 8, G = 11, H = TOP + 5 * G + 26, dx = W / n
  const svg = el('svg', {viewBox: `0 0 ${W} ${H}`, role: 'img', 'aria-label': `Picking hand, bar ${k + 1}`}), parts = [], names = sub === 4 ? ['', 'e', '&', 'a'] : ['', '&', 'a']
  for (let s = 0; s < 6; s++) svg.append(el('line', {class: 'st', x1: 0, x2: W, y1: TOP + s * G, y2: TOP + s * G}))
  for (let q = 0; q < n; q++) {
    const x = dx * (q + .5), s = strokes.find(o => o.slot === q), t = el('text', {x, y: H - 2, class: q % sub ? '' : 'b'}, q % sub ? (s ? names[q % sub] : '') : q / sub + 1), g = el('g')
    if (s?.kind === 'strum') g.append(arrow(x, TOP + (5 - Math.max(...s.strings)) * G, (Math.max(...s.strings) - Math.min(...s.strings)) * G, s.dir, !s.sure))
    else if (s) {
      s.strings.forEach(z => g.append(el('circle', {class: 'd', cx: x, cy: TOP + (5 - z) * G, r: 4})))
    }
    svg.append(g, t); if (s) parts.push({t: s.t, g, text: t})
  }
  return {svg, parts}
}
export const STYLE = {strum: 'Strum', pick: 'Pick', both: 'Strum and pick', rest: 'Rest'}

export function timeline(song, W, loop) {
  const H = 40, dur = song.bars.at(-1).end, X = t => t / dur * W
  const svg = el('svg', {class: 'tl', viewBox: `0 0 ${W} ${H}`, preserveAspectRatio: 'none', role: 'slider', tabindex: 0, 'aria-label': 'Song position', 'aria-valuemin': 0, 'aria-valuemax': Math.round(dur)})
  for (const s of song.sections) {
    const w = X(s.end) - X(s.start)
    svg.append(el('rect', {class: 'blk', 'data-s': s.first, x: X(s.start) + 1, y: 0, width: Math.max(1, w - 2), height: 22, rx: 6}))
    if (w > s.label.length * 7 + 10) svg.append(el('text', {x: X(s.start) + 8, y: 15}, s.label))
  }
  song.bars.forEach((b, i) => {
    const c = song.bar_conf[i], w = Math.max(1, X(b.end) - X(b.start) - 1.5)
    if (c === null) return
    const h = 2 + 10 * Math.max(0, Math.min(1, (c - .3) / .6))
    svg.append(el('rect', {class: 'cf' + (c < UNSURE ? ' low' : ''), x: X(b.start), y: 39 - h, width: w, height: h}, el('title', {}, `Bar ${i + 1}: ${c < UNSURE ? 'unsure' : c < .7 ? 'fairly sure' : 'sure'}`)))
  })
  if (loop) svg.append(el('rect', {class: 'lp', x: X(loop[0]), y: 0, width: X(loop[1]) - X(loop[0]), height: H, rx: 3}))
  const ph = el('line', {class: 'ph', x1: 0, x2: 0, y1: 0, y2: H}); svg.append(ph)
  return {svg, ph, X, dur}
}
