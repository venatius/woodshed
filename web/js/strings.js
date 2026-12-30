// Six strings that move the way strings do: plucked at a point, ringing in a few harmonics, dying away.
import {still} from './app.js'
import {UNSURE} from './draw.js'
const MODES = 5
export class Str {
  constructor(i) { this.i = i; this.a = new Float32Array(MODES); this.t0 = 0; this.from = 0; this.hz = 7 + i * 1.3 }
  // `at` and `from` run 0 to 1 along the string. `from` is where a finger stops it.
  pluck(at, amp, now, from = 0) {
    const u = Math.max(.04, Math.min(.96, (at - from) / (1 - from))), live = Math.exp(-(now - this.t0) * 2.2)
    for (let n = 0; n < MODES; n++) this.a[n] = this.a[n] * live * .4 + amp * Math.sin((n + 1) * Math.PI * u) / (n + 1) ** 1.6
    this.t0 = now; this.from = from
  }
  get level() { return Math.abs(this.a[0]) + Math.abs(this.a[1]) }
  energy(now) { return this.level * Math.exp(-(now - this.t0) * 2.2) }
  y(u, now) {
    if (u <= this.from) return 0
    const v = (u - this.from) / (1 - this.from), dt = now - this.t0
    let y = 0
    for (let n = 0; n < MODES; n++) y += this.a[n] * Math.sin((n + 1) * Math.PI * v) * Math.cos(2 * Math.PI * this.hz * (n + 1) * dt) * Math.exp(-dt * (2.2 + n * 1.4))
    return y
  }
  draw(c, x0, x1, y, now) {
    if (this.energy(now) < .05) { c.beginPath(); c.moveTo(x0, y); c.lineTo(x1, y); c.stroke(); return false }
    // A real string moves too fast to see, so a faint band shows how far it swings.
    const w = x1 - x0, N = Math.max(24, Math.round(w / 14)), dt = now - this.t0
    c.beginPath()
    for (const sign of [1, -1]) for (let q = 0; q <= N; q++) {
      const u = sign > 0 ? q / N : 1 - q / N, v = Math.max(0, (u - this.from) / (1 - this.from))
      let e = 0
      for (let n = 0; n < 3; n++) e += Math.abs(this.a[n] * Math.sin((n + 1) * Math.PI * v)) * Math.exp(-dt * (2.2 + n * 1.4))
      c.lineTo(x0 + u * w, y + sign * e * .8)
    }
    const a = c.globalAlpha; c.globalAlpha = a * .13; c.fillStyle = c.strokeStyle; c.fill(); c.globalAlpha = a
    c.beginPath()
    for (let q = 0; q <= N; q++) c.lineTo(x0 + q / N * w, y + this.y(q / N, now))
    c.stroke(); return true
  }
}
export function fit(cv) {
  const r = cv.getBoundingClientRect(), d = Math.min(2, devicePixelRatio || 1), w = Math.max(1, Math.round(r.width * d)), h = Math.max(1, Math.round(r.height * d))
  if (cv.width !== w || cv.height !== h) { cv.width = w; cv.height = h }
  const c = cv.getContext('2d'); c.setTransform(d, 0, 0, d, 0, 0)
  return {c, w: r.width, h: r.height}
}

// A soft plucked sound for strumming the home page (Karplus-Strong).
let ac; const made = {}
export function ping(midi, gain = .16) {
  ac ??= new AudioContext(); if (ac.state === 'suspended') ac.resume()
  if (!made[midi]) {
    const sr = ac.sampleRate, n = Math.round(sr / (440 * 2 ** ((midi - 69) / 12))), b = ac.createBuffer(1, sr * 1.6, sr), d = b.getChannelData(0)
    let last = 0
    for (let i = 0; i < n; i++) d[i] = last = last * .55 + (Math.random() * 2 - 1) * .45
    for (let i = n; i < d.length; i++) d[i] = .4985 * (d[i - n] + d[i - n + 1])
    for (let i = 0; i < 2000; i++) d[d.length - 1 - i] *= i / 2000
    made[midi] = b
  }
  const s = ac.createBufferSource(), g = ac.createGain(); s.buffer = made[midi]; g.gain.value = gain; s.connect(g).connect(ac.destination); s.start()
}

const NAMES = 24
export const REST = 1.2                               // seconds of quiet before the few bars come round again
/** The home page's strings. They play a few bars from the user's own song, and can be strummed. */
export function stage(cv) {
  let song = null, riff = null, follow = null, ontime = null
  const S = Array.from({length: 6}, (_, i) => new Str(i)), hits = []
  let raf, dead = false, t0 = performance.now() / 1000, k = 0, last = null, shape = null, seen = true, css = {}
  const clock = () => performance.now() / 1000
  const look = () => { const s = getComputedStyle(cv); css = {str: s.getPropertyValue('--string'), fret: s.getPropertyValue('--line'), play: s.getPropertyValue('--play'), ink: s.getPropertyValue('--play-ink')} }
  look()
  const Y = (s, h) => 26 + (5 - s) * (h - 52) / 5
  const lay = w => { const scale = Math.max(w, 900) / .72; return f => scale * (1 - 2 ** (-f / 12)) }
  const io = new IntersectionObserver(e => { seen = e[0].isIntersecting; if (seen) wake() }); io.observe(cv)
  const mo = new MutationObserver(() => { look(); wake() }); mo.observe(document.documentElement, {attributes: true})
  function wake() { if (!raf && !dead) raf = requestAnimationFrame(tick) }
  function hit(n, now, w) {
    const X = lay(w), from = n.fret ? X(n.fret) / w : 0
    S[n.string].pluck(Math.min(.97, from + (1 - from) * .72), 5.5 - n.string * .45, now, Math.min(.9, from))
    hits.push({...n, at: now}); if (hits.length > 40) hits.shift()
  }
  function tick() {
    raf = 0; if (dead || !cv.isConnected) return
    const now = clock(), {c, w, h} = fit(cv), X = lay(w)
    const led = riff && follow?.()                     // the sound's own clock, once someone presses play
    if (riff && (led != null || !still.matches) && document.visibilityState === 'visible') {
      const len = riff.end - riff.start, t = led ?? (now - t0) % (len + REST)
      if (t < (tick.t ?? 0)) k = 0
      if (t - (tick.t ?? 0) > .5) { while (k < riff.notes.length && riff.notes[k].t - riff.start < t) k++ }   // back from another tab
      while (k < riff.notes.length && riff.notes[k].t - riff.start <= t) { hit(riff.notes[k], now, w); k++ }
      tick.t = t; ontime?.(riff.start + t, led != null)
    }
    c.clearRect(0, 0, w, h)
    c.strokeStyle = css.fret; c.lineWidth = 1
    for (let f = 1; f <= NAMES; f++) { const x = Math.round(X(f)) + .5; if (x > w) break; c.beginPath(); c.moveTo(x, Y(5, h) - 10); c.lineTo(x, Y(0, h) + 10); c.stroke() }
    c.fillStyle = css.fret                             // the nut and the position dots, so it reads as a guitar neck
    c.fillRect(0, Y(5, h) - 10, 6, Y(0, h) - Y(5, h) + 20)
    for (const f of [3, 5, 7, 9, 12]) { const x = (X(f - 1) + X(f)) / 2; if (x > w) break; for (const y of f === 12 ? [1.5, 3.5] : [2.5]) { c.beginPath(); c.arc(x, Y(y, h), 7, 0, 7); c.fill() } }
    let moving = false
    S.forEach((s, i) => { c.strokeStyle = css.str; c.lineWidth = 2.6 - i * .3; moving = s.draw(c, 0, w, Y(i, h), now) || moving })
    for (const n of hits) {
      const age = now - n.at, life = Math.max(.35, Math.min(1.1, n.d || .5)); if (age > life + .25) continue
      const x = n.fret ? (X(n.fret - 1) + X(n.fret)) / 2 : 18, y = Y(n.string, h); if (x > w) continue
      const grow = Math.min(1, age / .09), a = age < life ? 1 : 1 - (age - life) / .25
      c.globalAlpha = Math.max(0, a); c.fillStyle = css.play
      c.beginPath(); c.arc(x, y, 14 * (.7 + .3 * grow), 0, 7); c.fill()
      c.fillStyle = css.ink; c.font = '600 14px Instrument,sans-serif'; c.textAlign = 'center'; c.textBaseline = 'middle'; c.fillText(n.fret, x, y + 1); c.globalAlpha = 1
    }
    if (seen && (moving || (riff && (led != null || !still.matches)))) wake()
    else if (led != null) wake()
  }
  // Crossing a string plucks it. Holding the button down lets it sound as well.
  const move = e => {
    const r = cv.getBoundingClientRect(), p = {x: e.clientX - r.left, y: e.clientY - r.top}
    if (last) for (let s = 0; s < 6; s++) {
      const y = Y(s, r.height)
      if ((last.y - y) * (p.y - y) <= 0 && last.y !== p.y) {
        S[s].pluck(p.x / r.width, Math.min(9, 3 + Math.abs(p.y - last.y) * .25) * (still.matches ? 0 : 1), clock()); wake()
        if (e.buttons & 1) ping((song?.tuning.strings[s] ?? [40, 45, 50, 55, 59, 64][s]) + (shape?.[s] ?? [0, 2, 2, 1, 0, 0][s]))
      }
    }
    last = p
  }
  const out = () => { last = null }
  cv.addEventListener('pointermove', move); cv.addEventListener('pointerleave', out)
  addEventListener('resize', wake); document.addEventListener('visibilitychange', wake); wake()
  return {wake, drive(clock_, each) { follow = clock_; ontime = each; wake() }, restart() { t0 = clock(); tick.t = 0; k = 0; wake() }, play(s, bars = 4) { song = s; riff = pickRiff(s, bars); shape = s?.chords.find(c => c.shape)?.shape.frets ?? null; t0 = clock(); tick.t = 0; k = 0; wake(); return riff }, close() { dead = true; cancelAnimationFrame(raf); io.disconnect(); mo.disconnect(); removeEventListener('resize', wake); document.removeEventListener('visibilitychange', wake) }}
}
// The four bars that were heard most clearly and have the most going on, away from plain strumming.
function pickRiff(song, bars) {
  const N = song?.versions?.main?.full; if (!N?.length) return null
  let best = null
  for (let b = 0; b + 4 <= song.bars.length; b++) {
    const ns = N.filter(n => n.bar >= b && n.bar < b + 4); if (ns.length < 12 || ns.length > 90) continue
    const v = ns.reduce((q, n) => q + n.conf, 0) / ns.length + Math.min(1, new Set(ns.map(n => n.string + ':' + n.fret)).size / 12) + .4 * ns.filter(n => n.role === 'lead').length / ns.length
      + 1.2 * new Set(ns.map(n => n.bar + ':' + Math.floor(n.slot / song.sub))).size / (4 * song.meter)      // something on most beats
    if (!best || v > best.v) best = {v, b, notes: ns}
  }
  if (!best) return null
  const sec = song.sections.findLast(s => s.first <= best.b)
  if (bars < 4) {                                      // a small screen shows the half with a doubtful note in it, or the first
    const half = best.notes.filter(n => n.bar < best.b + 2).some(n => n.conf < UNSURE) || !best.notes.some(n => n.conf < UNSURE) ? 0 : 2
    best.b += half; best.notes = best.notes.filter(n => n.bar >= best.b && n.bar < best.b + 2)
  }
  return {bars, notes: best.notes.sort((x, y) => x.t - y.t), start: song.bars[best.b].start, end: song.bars[best.b + bars - 1].end, bar: best.b + 1, section: sec?.label || ''}
}
