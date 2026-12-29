// The neck under the tab: where the hand sits, what rings now, what comes next and how soon.
import {Str, fit} from './strings.js'
import {still} from './app.js'
const FR = 17, NUT = 46
export function makeNeck(host, song) {
  const cv = document.createElement('canvas'); cv.className = 'neck'; cv.setAttribute('role', 'img'); cv.setAttribute('aria-label', 'Guitar neck'); host.replaceChildren(cv)
  const S = Array.from({length: 6}, (_, i) => new Str(i)), capo = song.capo
  let W = 0, H = 0, full = 0, left = 0, want = 0, board, hand = null, aimHand = null, rang = new Map(), css = {}, key = ''
  const X = f => NUT + (full - NUT - 8) * (1 - 2 ** (-f / 12)) / (1 - 2 ** (-FR / 12)), Y = s => H * .125 + (5 - s) * H * .15
  const mid = f => { const g = f + capo; return f === 0 ? (capo ? X(capo) - 41 : 20) : (X(g - 1) + X(g)) / 2 }
  function look() { const s = getComputedStyle(cv); css = {play: s.getPropertyValue('--play').trim(), ink: s.getPropertyValue('--play-ink').trim()} }
  function paint() {                                  // the wood and metal never change, so draw them once
    const d = Math.min(2, devicePixelRatio || 1); board = document.createElement('canvas'); board.width = full * d; board.height = H * d
    const c = board.getContext('2d'); c.scale(d, d)
    c.fillStyle = '#231a17'; c.fillRect(0, 0, full, H)
    let seed = 7; const rnd = () => (seed = seed * 16807 % 2147483647) / 2147483647
    for (let i = 0; i < 420; i++) { const y = rnd() * H, x = rnd() * full, l = 40 + rnd() * 260; c.strokeStyle = `rgba(${rnd() > .5 ? '10,6,5' : '88,62,50'},${.05 + rnd() * .16})`; c.lineWidth = .5 + rnd(); c.beginPath(); c.moveTo(x, y); c.bezierCurveTo(x + l / 3, y + rnd() * 2 - 1, x + l * .66, y + rnd() * 2 - 1, x + l, y); c.stroke() }
    const dot = (x, y) => { c.fillStyle = '#cfcabd'; c.beginPath(); c.arc(x, y, Math.min(7, H * .05), 0, 7); c.fill() }
    for (const f of [3, 5, 7, 9, 15, 17]) dot((X(f - 1) + X(f)) / 2, H / 2)
    for (const q of [.275, .725]) dot((X(11) + X(12)) / 2, H * q)
    for (let f = 1; f <= FR; f++) { const g = c.createLinearGradient(X(f) - 2, 0, X(f) + 2, 0); g.addColorStop(0, '#7b7e81'); g.addColorStop(.45, '#e6e7e8'); g.addColorStop(1, '#5e6164'); c.fillStyle = g; c.fillRect(X(f) - 1.75, 0, 3.5, H) }
    c.fillStyle = '#e2ddd0'; c.fillRect(NUT - 7, 0, 7, H)
  }
  function clamp(c) {                                 // the capo sits over the strings; open notes ring just behind it
    c.fillStyle = '#0f0f10'; c.strokeStyle = 'rgba(255,255,255,.22)'; c.lineWidth = 1; c.beginPath(); c.roundRect(X(capo) - 22, 2, 16, H - 4, 5); c.fill(); c.stroke()
    c.save(); c.translate(X(capo) - 13.5, H / 2); c.rotate(-Math.PI / 2); c.fillStyle = '#ededed'; c.font = '600 12px Instrument,sans-serif'; c.fillText('capo', 0, 0); c.restore()
  }
  let stale = true, dpr = 0
  new ResizeObserver(() => { stale = true }).observe(cv)   // asking the page for its size every frame is slow
  function size() {
    if (!stale && dpr === devicePixelRatio) return cv.getContext('2d')
    stale = false; const sharp = dpr === devicePixelRatio; dpr = devicePixelRatio
    const f = fit(cv); if (f.w === W && f.h === H && board && sharp) return f.c
    W = f.w; H = f.h; if (!W || !H) return f.c; full = Math.max(W, 1080); look(); paint(); return f.c
  }
  /** now and soon: notes. shape: chord shape held. t: song time. */
  return {
    look, el: cv,
    draw(now, soon, shape, t, playing) {
      if (!cv.isConnected) return false
      const c = size(), T = performance.now() / 1000
      if (!W || !H) return false                       // hidden, as on a phone held sideways
      const fr = [...now, ...soon].filter(n => n.fret).map(n => n.fret + capo), sf = shape?.frets.filter(f => f).map(f => f + capo) || []
      const use = fr.length ? fr : sf
      if (use.length) { const lo = Math.min(...use), hi = Math.max(...use); aimHand = hand && lo >= aimHand[0] && hi <= aimHand[1] && aimHand[1] - aimHand[0] <= 3 ? aimHand : [lo, Math.max(hi, lo + 3)] }
      if (aimHand) { const e = !hand || still.matches ? 1 : .22; hand = hand ? hand.map((v, i) => v + (aimHand[i] - v) * e) : [...aimHand] }
      if (full > W && aimHand) { const open = now.some(n => !n.fret) || shape?.frets.includes(0), o = mid(0) - 24, far = X(use.length ? Math.max(...use) : aimHand[1]), both = open && far - o < W - 40, a = both ? o : X(aimHand[0] - 1), b = both ? far : X(aimHand[1]); if (a < want + 20 || b > want + W - 20) want = Math.max(0, Math.min(full - W, (a + b - W) / 2)); left += (want - left) * (still.matches ? 1 : .2) } else left = want = 0
      for (const n of now) if (rang.get(n.string) !== n.id) { rang.set(n.string, n.id); if (playing && !still.matches) { const from = n.fret + capo ? X(n.fret + capo) / (full * 1.35) : 0; S[n.string].pluck(.86, 4.6 - n.string * .35, T, from) } }
      if (!now.length) rang.clear()
      c.clearRect(0, 0, W, H); c.save(); c.translate(-left, 0); c.drawImage(board, 0, 0, full, H)
      if (hand) { c.fillStyle = 'rgba(255,255,255,.075)'; c.beginPath(); c.roundRect(X(hand[0] - 1) + 3, 0, X(hand[1]) - X(hand[0] - 1) - 6, H, 6); c.fill() }
      let moving = hand ? Math.abs(hand[0] - aimHand[0]) + Math.abs(hand[1] - aimHand[1]) > .02 || Math.abs(want - left) > .5 : false
      S.forEach((s, i) => { c.strokeStyle = '#d6d1c4'; c.lineWidth = 3 - i * .38; moving = s.draw(c, 0, full * 1.35, Y(i), T) || moving })
      const r = Math.min(15, H * .1)
      c.textAlign = 'center'; c.textBaseline = 'middle'; if (capo) clamp(c)
      if (shape) shape.frets.forEach((f, s) => { if (f === null) return; c.strokeStyle = 'rgba(255,255,255,.5)'; c.lineWidth = 1.5; c.beginPath(); c.arc(mid(f), Y(s), r * .8, 0, 7); c.stroke() })
      for (const n of soon) {                         // the ring closes in as the note arrives
        const x = mid(n.fret), y = Y(n.string), left_ = Math.max(0, Math.min(1, (n.t - t) / 1.2))
        c.fillStyle = 'rgba(15,15,16,.82)'; c.beginPath(); c.arc(x, y, r, 0, 7); c.fill(); c.strokeStyle = css.play; c.lineWidth = 1.5; c.stroke()
        if (playing && left_ > .02) { c.globalAlpha = 1 - left_ * .8; c.beginPath(); c.arc(x, y, r + left_ * r * 1.1, 0, 7); c.stroke(); c.globalAlpha = 1 }
        c.fillStyle = '#ededed'; c.font = `500 ${Math.round(r)}px Instrument,sans-serif`; c.fillText(n.fret, x, y + 1)
      }
      for (const n of now) { const x = mid(n.fret), y = Y(n.string); c.fillStyle = css.play; c.beginPath(); c.arc(x, y, r + 1.5, 0, 7); c.fill(); c.fillStyle = css.ink; c.font = `600 ${Math.round(r * 1.1)}px Instrument,sans-serif`; c.fillText(n.fret, x, y + 1) }
      c.restore(); return moving
    },
  }
}
