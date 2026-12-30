import {app, api, h, DEMO, toast, theme, popover, closePop, store, swap, still, motion} from './app.js'
import {Player} from './player.js'
import {systems, chordBox, handBar, STYLE, timeline, barIndex, barFrac, UNSURE, FAIR} from './draw.js'
import {icon} from './icons.js'
import {art} from './library.js'
import {makeNeck} from './neck.js'
import {FINISHES, finishOf, setFinish, wear} from './finish.js'
import {videoPanel} from './video.js'

const mmss = t => `${Math.floor(t / 60)}:${String(Math.floor(t % 60)).padStart(2, '0')}`
const TECH = [['', 'Plain'], ['bend', 'Bend'], ['slide', 'Slide'], ['hammer', 'Hammer-on'], ['pull', 'Pull-off'], ['vibrato', 'Vibrato'], ['mute', 'Palm mute']]

export async function openSong(id, here = () => true) {
  // The sound starts loading beside the tab, not after it, from the bar this song was left at.
  const p = new Player(), was = store.get('last', {}); let song, more_ = () => {}
  if (was.id === id && was.t > 0) p.pos = was.t
  const sound = p.load(id, q => more_(q)); sound.catch(() => {})
  try { song = await api('/songs/' + id) } catch (x) {
    p.close(); if (!here()) return
    app.replaceChildren(h('div', {class: 'load'}, h('p', {}, x.message), h('a', {class: 'link', href: '#/'}, 'Back to all songs'))); return
  }
  if (!here()) return p.close()
  document.title = `${song.title}, Woodshed`; wear(id)
  let dead = false
  const ui = store.get('ui', {view: 'main', level: 'full', per: 2, count: true})
  if (ui.view === 'main' && !song.versions.main) ui.view = 'chords'
  let part = 'main', loop = null, a = null, ramp = null, passes = 0, sys = [], shown = -1, nk, tl, raf, curSys = -1, line = -1, sheet = [], selected
  const save = () => store.set('ui', ui)
  const beatGap = () => 60 / song.bpm

  // ---------- frame ----------
  const root = h('main', {class: 'play'}), top = h('div', {class: 'top'}), score = h('div', {class: 'score', tabindex: 0, role: 'region', 'aria-label': 'Tab. Left and right arrows move by bar, N opens the note being played, H the chord'}), side = h('aside', {class: 'side'})
  const stage = h('div', {class: 'stage'}, score, side), nw = h('div', {class: 'neckwrap'}), dock = h('div', {class: 'dock'})
  root.append(top, stage, nw, dock)

  const press = (b, on) => b.setAttribute('aria-pressed', String(on))
  const seg = (opts, get, set, label) => {
    const w = h('div', {class: 'seg', role: 'group', 'aria-label': label}), th = h('i', {class: 'thumb'})
    w.append(th, ...opts.map(([k, l, t]) => h('button', {title: t, 'aria-pressed': String(get() === k), onclick: () => { set(k); w.sync() }}, l)))
    w.sync = () => { [...w.querySelectorAll('button')].forEach((b, i) => { const on = opts[i][0] === get(); press(b, on); if (on && b.offsetWidth) { th.style.width = b.offsetWidth + 'px'; th.style.transform = `translateX(${b.offsetLeft}px)` } }) }
    return w
  }
  let segs = []
  function drawTop() {
    const t = song.tuning, at = [...top.querySelectorAll('button')].indexOf(document.activeElement)
    if (!segs.length) segs = [seg([['main', 'Guitar part', 'What the record plays, as one part you can perform (1)'], ['finger', 'Fingerstyle', 'Bass, tune and chords on one guitar (2)'], ['chords', 'Chords', 'Lyrics, chords and strumming (3)']], () => ui.view, k => view(k), 'View'),
      seg([['easy', 'Easy'], ['full', 'Full']], () => ui.level, k => { ui.level = k; save(); draw() }, 'Difficulty')]
    segs[1].classList.toggle('gone', ui.view === 'chords')
    const pic = art(song); pic.style.viewTransitionName = 'art'
    const old = top.querySelector('.who .art')
    top.replaceChildren(h('div', {class: 'who'}, h('a', {class: 'ico', href: '#/', 'aria-label': 'Back to all songs'}, icon('back')), old || pic, h('div', {class: 'name'}, h('h1', {}, song.title), h('span', {}, song.artist || ''))),
      h('div', {class: 'views', style: 'display:flex;gap:8px'}, ...segs),
      h('div', {class: 'acts'}, h('button', {class: 'setup num', title: 'Tuning and capo', onclick: e => setup(e.currentTarget)}, icon('tune'), h('span', {}, t.name + (song.capo ? `, capo ${song.capo}` : '')), h('span', {class: 'opt', style: 'color:var(--ink3)'}, `${song.key.name}, ${Math.round(song.bpm)} bpm`)),
        DEMO ? null : h('button', {class: 'ico', 'aria-label': 'Watch the hands in a video', title: 'Watch the hands in a video', onclick: e => video(e.currentTarget)}, icon('video')),
        h('button', {class: 'ico more', 'aria-label': 'More', title: 'More', onclick: e => more(e.currentTarget)}, icon('more'))))
    segs.forEach(x => x.sync())
    if (at >= 0) top.querySelectorAll('button')[at]?.focus({preventScroll: true})
  }
  function setup(anchor) {
    let tn = song.tuning.name, cp = song.capo
    const ts = h('select', {'aria-label': 'Tuning', onchange: e => tn = e.target.value}, ...Object.keys(song.tunings).map(k => h('option', {value: k, selected: k === tn}, k)))
    const cs = h('select', {'aria-label': 'Capo', onchange: e => cp = +e.target.value}, ...Array.from({length: 10}, (_, i) => h('option', {value: i, selected: i === cp}, i ? 'Fret ' + i : 'None')))
    const c = song.tuning.cents
    popover(anchor, [h('h3', {}, 'Tuning and capo'), h('p', {}, 'The recording cannot prove these. Pick the setup that feels right and the whole tab is rewritten for it.'),
      h('div', {class: 'opts'}, ...song.setups.map(s => h('button', {title: s.why, 'aria-pressed': String(s.tuning === song.tuning.name && s.capo === song.capo), onclick: () => fix({kind: 'setup', tuning: s.tuning, capo: s.capo})}, s.tuning + (s.capo ? `, capo ${s.capo}` : '')))),
      h('label', {}, 'Tuning'), ts, h('label', {}, 'Capo'), cs,
      song.too_low ? h('p', {style: 'margin-top:12px'}, `${song.too_low} heard notes are lower than this setup can play, so they are left out. A lower tuning or capo would bring them back.`) : null,
      Math.abs(c) >= 8 ? h('p', {style: 'margin-top:12px'}, `This recording is ${Math.abs(Math.round(c))} cents ${c > 0 ? 'sharp' : 'flat'}. Tune to match it if you play along.`) : null,
      h('div', {class: 'foot'}, h('span'), h('button', {class: 'btn main', onclick: () => fix({kind: 'setup', tuning: tn, capo: cp})}, 'Rewrite the tab'))])
  }
  // When two setups explain the recording equally well, only the player knows. One tap settles it.
  function ask() {
    const say = s => s.tuning + (s.capo ? `, capo ${s.capo}` : ''), done = () => { store.set('setup', {...store.get('setup', {}), [id]: 1}); note.remove() }
    const note = h('div', {class: 'notice ask', role: 'status'}, h('span', {}, 'Two setups fit this recording. Which do you play?'),
      ...song.setups.slice(0, 2).map(s => h('button', {class: 'btn', title: s.why, onclick: () => { done(); if (s.tuning !== song.tuning.name || s.capo !== song.capo) fix({kind: 'setup', tuning: s.tuning, capo: s.capo}) }}, say(s))), h('button', {class: 'link', onclick: done}, 'Not sure'))
    root.append(note)
  }
  function more(anchor) {
    const parts = song.parts.length > 1 ? [h('label', {}, 'Which guitar'), h('div', {class: 'opts'}, ...song.parts.map(q => h('button', {'aria-pressed': String(part === q.id), onclick: () => { part = q.id; ui.view = 'main'; save(); closePop(); drawTop(); draw() }}, q.label)))] : []
    popover(anchor, [h('h3', {}, 'More'),
      ...parts, h('label', {}, 'Bars on each line'), h('div', {class: 'opts'}, ...[1, 2, 3, 4].map(n => h('button', {'aria-pressed': String(ui.per === n), onclick: () => { ui.per = n; save(); closePop(); draw() }}, n))),
      h('label', {}, 'Repeated strums'), h('div', {class: 'opts'}, ...[['short', 'Once, then the rhythm'], ['all', 'Every note']].map(([k, l]) => h('button', {'aria-pressed': String((ui.strums || 'short') === k), onclick: () => { ui.strums = k; open.clear(); save(); closePop(); draw() }}, l))),
      h('label', {}, 'Feel'), h('div', {class: 'opts'}, h('button', {'aria-pressed': String(song.sub === 4), onclick: () => fix({kind: 'sub', sub: 4})}, 'Straight'), h('button', {'aria-pressed': String(song.sub === 3), onclick: () => fix({kind: 'sub', sub: 3})}, 'Shuffle or triplets')),
      h('label', {class: 'ck'}, h('input', {type: 'checkbox', checked: !!ui.concert, onchange: e => { ui.concert = e.target.checked; save(); draw() }}), 'Show real chord names, ignoring the capo'),
      h('label', {}, `Guitar finish: ${finishOf(id)[0]}`), h('div', {class: 'opts'}, ...FINISHES.map(([n, c], k) => h('button', {class: 'fin', title: n, 'aria-label': n, 'aria-pressed': String(finishOf(id)[0] === n), style: `background:${c}`, onclick: () => { setFinish(id, k); nk?.look(); frame(true, true); more(anchor) }}))),
      h('hr'), h('div', {class: 'menu'},
        h('button', {onclick: () => setup(anchor)}, 'Tuning and capo'),
        DEMO ? null : h('button', {onclick: () => video(anchor)}, 'Watch the hands in a video'),
        DEMO ? null : h('button', {onclick: () => compare(anchor)}, 'Compare with a tab'),
        DEMO ? null : h('button', {title: 'Uses the newest version of Woodshed. Your fixes are kept.', onclick: () => { closePop(); api(`/songs/${id}/redo`, 'POST').then(() => { toast('Listening again in the background. Keep playing.'); watch() }, x => toast(x.message)) }}, 'Listen again'),
        DEMO ? null : h('button', {onclick: () => rename(anchor)}, 'Fix name or lyrics'),
        song.youtube ? h('a', {target: '_blank', rel: 'noopener', href: `https://www.youtube.com/watch?v=${song.youtube}&t=${Math.floor(p.time)}s`}, 'Open on YouTube from here') : null,
        h('button', {onclick: () => fix({kind: 'undo'})}, 'Undo last fix', h('kbd', {}, 'Ctrl Z')),
        h('button', {onclick: () => { theme(document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark'); nk?.look(); frame(true, true) }}, 'Light or dark'),
        h('button', {onclick: () => { motion(still.matches); more(anchor) }}, 'Animation', h('span', {style: 'color:var(--ink3)'}, still.matches ? 'Off' : 'On')),
        h('button', {onclick: () => help(anchor)}, 'Keyboard shortcuts', h('kbd', {}, '?')))])
  }
  function help(anchor) {
    const k = [['Space', 'Play or pause'], ['← →', 'One bar back or on'], ['Shift ← →', 'Previous or next section'], ['↑ ↓', 'Speed'], ['[ and ]', 'Loop start and end'], ['L', 'Loop this section, or stop looping'], ['R', 'Speed up a little after each loop'], ['C', 'Count-in'], ['M', 'Mute the recorded guitar'], ['S', 'Hear only the guitar'], ['1 2 3', 'Guitar part, fingerstyle, chords'], ['E', 'Easy or full'], ['Page Up / Down', 'Sections, for foot pedals'], ['N', 'Fix the note being played'], ['H', 'Fix the chord being played'], ['Ctrl Z', 'Undo last fix']]
    popover(anchor, [h('h3', {}, 'Keyboard'), h('div', {class: 'keysheet'}, ...k.flatMap(([a, b]) => [h('span', {}, h('kbd', {}, a)), h('span', {}, b)]))])
  }
  function rename(anchor) {
    const t = h('input', {type: 'text', value: song.title, 'aria-label': 'Title'}), r = h('input', {type: 'text', value: song.artist || '', 'aria-label': 'Artist'})
    popover(anchor, [h('h3', {}, 'Fix name or lyrics'), h('p', {}, song.lyrics_source.from === 'LRCLIB' ? 'Lyrics came from LRCLIB. If they are for the wrong song, correct the name.' : 'No published lyrics matched this name, so these are what the app heard.'),
      h('label', {}, 'Title'), t, h('label', {}, 'Artist'), r, h('div', {class: 'foot'}, h('span'), h('button', {class: 'btn main', onclick: () => api(`/songs/${id}/meta`, 'PATCH', {title: t.value, artist: r.value}).then(() => { closePop(); toast('Looking the lyrics up again'); watch() }, x => toast(x.message))}, 'Look up again'))])
  }
  const video = anchor => videoPanel({id, anchor, song: () => song, fix, alive: () => !dead, reload: async () => { song = await api('/songs/' + id); drawTop(); draw() }})
  function compare(anchor) {
    const box = h('textarea', {placeholder: 'Paste a tab or chord sheet here', 'aria-label': 'Tab or chord sheet'}), out = h('div')
    popover(anchor, [h('h3', {}, 'Compare with a tab'), h('p', {}, 'Copy a tab or chord sheet from any site and paste it. You will see where it agrees with the recording. It stays on this laptop.'), box, out,
      h('div', {class: 'foot'}, song.artist ? h('a', {class: 'link', target: '_blank', rel: 'noopener', href: 'https://www.songsterr.com/?pattern=' + encodeURIComponent(song.artist + ' ' + song.title)}, 'Find one on Songsterr') : h('span'),
        h('button', {class: 'btn main', onclick: async () => {
          try {
            const r = await api(`/songs/${id}/compare`, 'POST', {text: box.value}), L = []
            if (r.chords) {
              L.push(`Chords: ${Math.round(r.chords.agree * 100)}% agreement.`)
              if (r.chords.only_theirs.length) L.push(`Only in the pasted sheet: ${r.chords.only_theirs.join(', ')}.`)
              if (r.chords.only_mine.length) L.push(`Only heard by the app: ${r.chords.only_mine.join(', ')}.`)
            }
            if (r.capo !== null && r.capo !== song.capo) L.push(`The sheet says ${r.capo ? 'capo ' + r.capo : 'no capo'}. This tab uses ${song.capo ? 'capo ' + song.capo : 'none'}.`)
            if (r.tab) L.push(`Tab: ${Math.round(r.tab.matched * 100)}% of its ${r.tab.notes} notes match what was heard` + (r.tab.same_position !== null ? `, ${Math.round(r.tab.same_position * 100)}% of those in the same place on the neck.` : '.'))
            out.replaceChildren(...L.map(x => h('p', {style: 'margin:8px 0 0;color:var(--ink)'}, x)),
              r.tab?.moves.length ? h('button', {class: 'btn', style: 'margin-top:12px', onclick: () => fix({kind: 'moves', moves: r.tab.moves})}, `Use its fingering for ${r.tab.moves.length} notes`) : '')
          } catch (x) { out.replaceChildren(h('p', {class: 'err'}, x.message)) }
        }}, 'Compare'))], true)
  }

  // ---------- fixes ----------
  let saving = false
  async function fix(body) {
    if (saving) return toast('Still saving the last fix', true)
    const pop = document.getElementById('pop'), was = pop.firstChild
    saving = true; pop.inert = true; toast('Saving…', true)
    try {
      const next = await api(`/songs/${id}/fix`, 'POST', body)
      if (dead) return
      song = next
      if (pop.firstChild === was) closePop()
      const keep = score.scrollTop
      drawTop(); draw(); score.scrollTop = keep; toast(body.kind === 'undo' ? 'Undone' : 'Saved')
    } catch (x) { toast(x.message) } finally { saving = false; pop.inert = false }
  }
  const strings = () => song.tuning.strings.map(m => m + song.capo)
  function fixNote(n, g) {
    if (!n.key) return toast('This note is arranged, not heard. Fix it in the Guitar part view, Full.')
    selected?.classList.remove('sel'); selected = g; g.classList.add('sel')
    const midi = strings()[n.string] + n.fret, spots = strings().map((o, s) => [s, midi - o]).filter(([, f]) => f >= 0 && f <= 20)
    const nm = ['low E', 'A', 'D', 'G', 'B', 'high E'], f = h('input', {type: 'number', min: 0, max: 22, value: n.fret, 'aria-label': 'Fret', style: 'width:88px'})
    popover(g, [h('h3', {}, `Fret ${n.fret}, ${nm[n.string]} string`), h('p', {}, n.fixed ? 'You fixed this note.' : n.conf < UNSURE ? 'The app is unsure about this one.' : n.conf < FAIR ? 'Probably right. Worth a check by ear.' : 'Heard clearly.'),
      h('label', {}, 'Same note, somewhere else'), h('div', {class: 'opts'}, ...spots.map(([s, fr]) => h('button', {'aria-pressed': String(s === n.string), onclick: () => fix({kind: 'note', key: n.key, string: s, fret: fr})}, `${nm[s]} ${fr}`))),
      h('label', {}, 'Wrong note? Change the fret'), h('div', {style: 'display:flex;gap:8px'}, f, h('button', {class: 'btn', onclick: () => f.value === '' ? f.focus() : fix({kind: 'note', key: n.key, string: n.string, fret: +f.value})}, 'Change')),
      h('label', {}, 'How it is played'), h('div', {class: 'opts'}, ...TECH.map(([k, l]) => h('button', {'aria-pressed': String((n.tech || '') === k), onclick: () => fix({kind: 'note', key: n.key, tech: k})}, l))),
      h('div', {class: 'foot'}, h('button', {class: 'link', onclick: () => fix({kind: 'note', key: n.key, delete: true})}, 'Remove this note'), h('button', {class: 'link', onclick: () => fix({kind: 'bar_ok', bar: n.bar})}, 'This bar is right'))])
  }
  async function fixChord(start, anchor) {
    const c = song.chords.find(x => x.start.toFixed(2) === start); if (!c?.name) return
    const inp = h('input', {type: 'text', value: c.name, 'aria-label': 'Chord name', spellcheck: 'false'}), all = h('input', {type: 'checkbox', checked: true})
    let sh = []
    try { sh = (await api(`/shapes?label=${encodeURIComponent(c.label)}&tuning=${encodeURIComponent(song.tuning.name)}&capo=${song.capo}`)).shapes } catch {}
    popover(anchor, [h('h3', {}, c.played + (song.capo ? ` shape, sounds as ${c.name}` : '')), h('label', {}, 'Another way to play it'),
      h('div', {class: 'opts'}, ...sh.slice(0, 6).map(s => h('button', {class: 'shapebtn', 'aria-label': 'Frets ' + s.frets.map(f => f ?? 'x').join(' '), 'aria-pressed': String(String(s.frets) === String(c.shape?.frets)), onclick: () => fix({kind: 'shape', label: c.label, frets: s.frets})}, chordBox(s, true)))),
      h('label', {}, 'Wrong chord? Type the real one, as it sounds without a capo'), inp, h('label', {class: 'ck'}, all, `Everywhere ${c.name} appears`),
      h('div', {class: 'foot'}, h('span'), h('button', {class: 'btn main', onclick: () => fix({kind: 'chord', start: c.start, label: inp.value.trim(), everywhere: all.checked})}, 'Change chord'))])
  }

  // ---------- drawing ----------
  // Easy has its own simpler shapes, so the chord box, the neck and the tab always agree.
  const held = c => ui.level === 'easy' && ui.view !== 'chords' && c?.easy || c?.shape
  const notes = () => song.versions[ui.view === 'finger' ? 'finger' : part]?.[ui.level] || []
  // What the picking hand does in the version on screen. The chord sheet goes with the guitar part.
  const picking = () => (ui.view === 'finger' ? song.hands.finger : ui.view === 'chords' ? song.hands.main : song.hands[part])?.[ui.view === 'chords' ? 'full' : ui.level] || {strokes: [], styles: []}
  let sorted = [], maxd = 1
  const open = new Set()                                // bars showing every note of a repeated strum
  let lines = new Map()
  const seen = new IntersectionObserver(es => { for (const e of es) if (e.isIntersecting) { lines.get(e.target)?.fill(); seen.unobserve(e.target) } }, {root: score, rootMargin: '900px 0px'})
  function draw() {
    const real = ui.view === 'main'
    if (ui.view === 'chords') { sys = []; drawSheet(); sorted = [] } else {
      sheet = []
      const N = notes()
      sorted = [...N].sort((x, y) => x.t - y.t); maxd = 1
      // A note rings until its string is played again.
      const last = {}
      for (const n of sorted) { n.off = n.t + Math.max(.12, Math.min(n.d, 1.5)); const q = last[n.string]; if (q) q.off = Math.min(q.off, n.t - .02); last[n.string] = n }
      const w = Math.max(320, score.clientWidth - 40)
      sys = systems(song, N, {width: w, per: w < 560 ? 1 : ui.per, strokes: real && ui.level === 'full' ? picking().strokes : null, loop, showConf: real, concert: ui.concert, short: real && ui.level === 'full' && ui.strums !== 'all', open})
      if (!N.length) score.replaceChildren(h('p', {class: 'hint', style: 'padding:24px'}, 'No guitar was heard in this recording. Try the Fingerstyle or Chords view.'))
      else score.replaceChildren(...sys.map(s => s.svg))
      seen.disconnect(); lines = new Map(sys.map(s => [s.svg, s])); sys.forEach(s => seen.observe(s.svg))
    }
    nk = makeNeck(nw, song)
    drawTimeline(); curSys = -1; line = -1; shown = -1; hb = -1; frame(true)
  }
  function drawSheet() {
    const root = h('div', {class: 'sheet'}); sheet = []
    const ch = song.chords.filter(c => c.name)
    for (const s of song.sections) {
      root.append(h('h3', {}, s.label))
      // Named the same way as the picking hand panel: what most of the section's bars do.
      const most = picking().styles.map(r => [Math.min(r.last, s.last) - Math.max(r.first, s.first) + 1, r.kind]).filter(r => r[0] > 0).sort((a, b) => b[0] - a[0])[0]?.[1] || s.pattern.kind
      if (most !== 'rest') root.append(h('p', {class: 'how'}, `${most === 'strum' && s.pattern.kind === 'strum' ? s.pattern.label : STYLE[most] || s.pattern.label}${most === 'strum' && s.pattern.kind === 'strum' && s.pattern.slots.length ? ': ' + s.pattern.slots.map(q => q.dir === 'D' ? 'down' : 'up').join(' ') : ''}`))
      const lines = song.lyrics.filter(l => l.start >= s.start - 1.2 && l.start < s.end - 1.2)
      const inSec = ch.filter(c => c.start >= s.start - 0.05 && c.start < s.end - 0.05), used = new Set()
      const chip = c => { const e = h('span', {}, ui.concert ? c.name : c.played); sheet.push({c, e}); used.add(c); return e }
      const rowOf = list => { if (!list.length) return; const d = h('div', {class: 'bars'}); list.forEach(c => { const e = chip(c); e.className = 'cc'; d.append(e) }); root.append(d) }
      lines.forEach((l, i) => {
        const from = i ? l.start - 0.25 : s.start - 0.05, to = lines[i + 1] ? lines[i + 1].start - 0.25 : s.end - 0.05
        const mine = inSec.filter(c => c.start >= from && c.start < to && !used.has(c))
        const pre = mine.filter(c => c.start < l.start - 1.2); rowOf(pre)
        const last = l.words.at(-1)?.t ?? l.end, tail = mine.filter(c => c.start > last + 1.2)
        const row = h('div', {class: 'ln'}); const ws = l.words.map((w, k) => { const e = h('span', {class: 'w'}, w.w + ' '); row.append(e); return {w, e, end: l.words[k + 1]?.t ?? l.end} })
        for (const c of mine) {
          if (pre.includes(c) || tail.includes(c)) continue
          const at = ws.filter(x => x.w.t <= c.start + 0.12).at(-1) || ws[0]; if (!at) continue
          const e = chip(c); e.className = 'c'
          const n = at.e.querySelectorAll('.c').length; if (n) e.style.left = n * 46 + 'px'
          at.e.append(e); if (at.e.offsetWidth === 0) at.e.style.minWidth = ''
        }
        ws.forEach(x => { const c = x.e.querySelectorAll('.c'); if (c.length) x.e.style.minWidth = [...c].reduce((q, y) => q + y.textContent.length * 13 + 10, 0) + 'px' })
        root.append(row); sheet.push({l, row, ws}); rowOf(tail)
      })
      // Without words the chords are laid out bar by bar. A bar with no new chord keeps the last one.
      if (!lines.length) root.append(h('div', {class: 'grid4'}, ...song.bars.slice(s.first, s.last + 1).map((b, k) => {
        const mine = inSec.filter(c => c.start >= b.start - .05 && c.start < b.end - .05), cell = h('div', {class: 'cell'}, h('small', {class: 'num'}, s.first + k + 1))
        if (!mine.length) cell.append(h('span', {class: 'same', title: 'Same chord'}, '%'))
        for (const c of mine) { const e = chip(c); e.className = 'cc'; e.style.gridColumn = Math.min(song.meter, 1 + Math.round(barFrac(b, c.start) * song.meter)); cell.append(e) }
        cell.style.setProperty('--m', song.meter); return cell
      })))
    }
    score.replaceChildren(root)
  }
  let hb = -1, hand = null
  const time = h('div', {class: 'time'}), peek = h('span', {class: 'peek num'}), clock = h('div', {class: 'clock num'}), pp = h('button', {class: 'pp', 'aria-label': 'Play'})
  const spd = h('output', {class: 'num'}), loopB = h('button', {class: 'tog', title: 'Loop this section (L)', onclick: () => toggleLoop()}, icon('loop'), h('span', {}, 'Loop')), rampB = h('button', {class: 'tog', title: 'Speed up 5% after each loop (R)', onclick: () => toggleRamp()}, icon('ramp'), h('span', {}, 'Build up speed')), cntB = h('button', {class: 'tog', title: 'One bar of clicks before playing (C)', onclick: () => { ui.count = !ui.count; save(); press(cntB, ui.count) }}, icon('count'), h('span', {}, 'Count-in'))
  function drawTimeline() {
    tl = timeline(song, Math.max(300, time.clientWidth || innerWidth - 40), loop); time.replaceChildren(tl.svg, peek)
    tl.svg.addEventListener('pointermove', e => { const t = at(e), k = barIndex(song.bars, t); peek.style.left = Math.max(48, Math.min(time.clientWidth - 48, tl.X(t))) + 'px'; peek.textContent = `${sectAt(t).label}, bar ${k + 1}` })
    let from = null
    const at = e => { const r = tl.svg.getBoundingClientRect(); return Math.max(0, Math.min(1, (e.clientX - r.left) / r.width)) * tl.dur }
    tl.svg.addEventListener('pointerdown', e => { from = at(e); tl.svg.setPointerCapture(e.pointerId) })
    tl.svg.addEventListener('pointerup', e => {
      if (from === null) return
      const to = at(e), [x, y] = [Math.min(from, to), Math.max(from, to)]; from = null
      if (y - x > 1.5) { setLoop([song.bars[barIndex(song.bars, x + .3)].start, song.bars[barIndex(song.bars, y - .3)].end]) } else go(to)
    })
  }
  const vol = (k, v) => { p.volume(k, v); const r = dock.querySelector(`[data-stem=${k}]`), l = r.parentElement; r.value = v; l.style.setProperty('--v', v); l.classList.toggle('off', v < .03) }
  dock.append(time, h('div', {class: 'left'}, clock, loopB, rampB, cntB),
    h('div', {class: 'keys'}, h('button', {class: 'ico', 'aria-label': 'Previous section', title: 'Previous section', onclick: () => sect(-1)}, icon('prev')), pp, h('button', {class: 'ico', 'aria-label': 'Next section', title: 'Next section', onclick: () => sect(1)}, icon('next')),
      h('div', {class: 'step', title: 'Speed (up and down arrows)'}, h('button', {'aria-label': 'Slower', onclick: () => speed(-.05)}, '−'), spd, h('button', {'aria-label': 'Faster', onclick: () => speed(.05)}, '+'))),
    h('div', {class: 'mix'}, ...[['guitar', 'Guitar'], ['vocals', 'Vocals'], ['bass', 'Bass'], ['drums', 'Drums'], ['rest', 'Other']].map(([k, l]) => h('label', {title: `${l} volume: drag, or double-click to mute`, ondblclick: () => vol(k, p.vol[k] ? 0 : 1)}, h('input', {type: 'range', min: 0, max: 1, step: .05, value: 1, 'aria-label': l + ' volume', 'data-stem': k, oninput: e => vol(k, +e.target.value)}), h('span', {}, l)))))
  const setVol = vol
  press(cntB, ui.count); press(loopB, false); press(rampB, false)
  const glyph = on => { pp.innerHTML = on ? '<svg viewBox="0 0 24 24"><path d="M6 4h4v16H6zM14 4h4v16h-4z"/></svg>' : '<svg viewBox="0 0 24 24"><path d="M7 4l14 8-14 8z"/></svg>'; pp.setAttribute('aria-label', on ? 'Pause' : 'Play') }
  const showSpeed = () => { spd.textContent = Math.round(p.rate * 100) + '%' }
  glyph(false); showSpeed()

  // ---------- transport ----------
  let want = false
  const go = (t, still) => { p.seek(t); frame(true, still) }
  function toggle() {
    if (p.failed) return toast('The sound for this song could not be opened.')
    if (!p.ready) { want = !want; pp.classList.toggle('want', want); return }
    if (p.playing || p.starting) { p.pause(); glyph(false); frame(true) } else { p.play(ui.count ? {n: song.meter, gap: beatGap()} : null); glyph(true); wake() }
  }
  pp.onclick = toggle
  p.onend = () => { glyph(false); frame(true) }
  p.onlost = () => { glyph(false); frame(true); toast('This part of the recording did not load. Press Play to try again.') }
  p.onloop = () => { passes++; if (ramp) { const r = Math.min(ramp, p.rate + .05); if (r > p.rate + .001) { p.setRate(r); showSpeed(); toast(`Loop ${passes + 1}, ${Math.round(r * 100)}%`) } } }
  function speed(d) { p.setRate(Math.round(Math.max(.3, Math.min(1.25, p.rate + d)) * 100) / 100); showSpeed() }
  function setLoop(l) { loop = l; passes = 0; p.setLoop(l); press(loopB, !!l); if (!l && ramp) toggleRamp(); const s = score.scrollTop; draw(); stay(s) }
  // Keep the page where it was, unless that would hide the line being played.
  function stay(y) { const r = sys[curSys]?.svg, now = score.scrollTop; if (!r) return void (score.scrollTop = y); const top = r.getBoundingClientRect().top - score.getBoundingClientRect().top + now; if (top >= y - 4 && top + r.clientHeight <= y + score.clientHeight + 4) score.scrollTop = y }
  const sectAt = t => song.sections.findLast(s => s.start <= t + .05) || song.sections[0]
  function toggleLoop() { if (loop) setLoop(null); else { const s = sectAt(p.time); setLoop([s.start, s.end]) } }
  function toggleRamp() {
    if (ramp) { ramp = null; press(rampB, false); return }
    ramp = 1; press(rampB, true); if (!loop) toggleLoop()
    if (p.rate >= 1) { p.setRate(.6); showSpeed() }
    toast('Starts slow and gains 5% every time the loop comes round')
  }
  const bar = d => { const i = barIndex(song.bars, p.time), t = song.bars[Math.max(0, Math.min(song.bars.length - 1, i + d))].start; go(d < 0 && p.time - song.bars[i].start > .6 ? song.bars[i].start : t) }
  const sect = d => { const k = song.sections.indexOf(sectAt(p.time)); go(song.sections[Math.max(0, Math.min(song.sections.length - 1, k + d))].start) }

  // ---------- follow the music ----------
  // Only touch what changed: most frames move the cursor and nothing else.
  const lit = (e, on, cls = 'on') => { if (e._on !== on) { e._on = on; e.classList.toggle(cls, on) } }
  // The sound card's clock moves in steps of about 20 ms, which looks like stutter. Follow screen time and lean towards it.
  let near = 0, tick = 0
  const smooth = now => {
    const raw = p.time, next = near + (now - tick) / 1000 * p.rate, off = raw - next
    tick = now
    return near = p.playing && p.ctx.currentTime > p.startAt + p.lag && Math.abs(off) < .12 ? next + off * .08 : raw
  }
  let shownSec = -1
  function frame(force, still, t = p.time) {
    const sec = Math.floor(t)
    if (sec !== shownSec || force) { shownSec = sec; clock.innerHTML = `<b>${mmss(t)}</b> / ${mmss(song.duration || p.duration)}`; tl.svg.setAttribute('aria-valuenow', sec) }
    tl.ph.style.transform = `translateX(${tl.X(t)}px)`
    if (sys.length) {
      let k = sys.findLastIndex(s => s.start <= t + .001); if (k < 0) k = 0
      if (k !== curSys) {
        if (sys[curSys]) { const o = sys[curSys]; [o.cur, ...o.nodes.map(n => n.g), ...o.bars, ...o.names.map(x => x.e), ...o.strokes.map(x => x.e), ...o.words.map(w => w.e)].forEach(x => lit(x, false)) }
        const box = sys[k].svg.getBoundingClientRect(), sb = score.getBoundingClientRect()       // measured before anything changes, so it costs nothing
        sys[k].fill(); sys[k + 1]?.fill()
        curSys = k; sys.forEach((s, i) => s.svg.classList.toggle('past', i < k && p.playing))
        if (!still) score.scrollTo({top: score.scrollTop + box.top - sb.top - (k ? Math.min(96, score.clientHeight * .16) : 8), behavior: force || !p.playing ? 'auto' : 'smooth'})
      }
      const s = sys[k], x = s.x(t); s.cur.style.transform = `translateX(${x}px)`; lit(s.cur, true)
      for (const {n, g} of s.nodes) lit(g, t >= n.t - .01 && t < n.off)
      const bk = barIndex(song.bars, t) - s.first; s.bars.forEach((b, i) => lit(b, i === bk))
      for (const {c, e} of s.names) lit(e, p.playing && t >= c.start - .02 && t < c.end - .02)
      for (const x of s.strokes) lit(x.e, p.playing && t >= x.t - .02 && t < x.t + .14)
      for (const w of s.words) lit(w.e, t >= w.w.t && t < w.end)
    }
    if (sheet.length) {
      let act = null
      for (const s of sheet) {
        if (s.c) lit(s.e, t >= s.c.start && t < s.c.end)
        else { const on = t >= s.l.start - .1 && t < s.l.end; lit(s.row, on); if (on) act = s; s.ws.forEach(w => lit(w.e, on && t >= w.w.t && t < w.end, 'sung')) }
      }
      // Between sung lines, stay with the last thing that started.
      const from = s => s.c ? s.c.start : s.l.start - .1
      act ??= sheet.reduce((q, s) => from(s) <= t + .02 && (!q || from(s) >= from(q)) ? s : q, null) ?? sheet[0]
      if (act !== line) { line = act; (act.row || act.e).scrollIntoView({block: act.row || force ? 'center' : 'nearest', behavior: force ? 'auto' : 'smooth'}) }
    }
    const lo = sorted.findIndex(n => n.t > t - 3), now = [], soon = []
    if (lo >= 0) {
      let nt = null
      for (let i = lo; i < sorted.length; i++) {
        const n = sorted[i]
        if (n.t <= t + .01) { if (t < n.off) now.push(n) } else { nt ??= n.t; if (n.t > nt + .06 || n.t > t + 2.5) break; soon.push(n) }
      }
    }
    const ci = song.chords.findIndex(c => t >= c.start - .02 && t < c.end - .02), c = song.chords[ci] ?? (t < song.chords[0]?.start ? song.chords.find(x => x.name) : undefined)
    const taken = new Set(now.map(n => n.string))
    neckMoving = nk.draw(now, soon.filter(n => !taken.has(n.string) || !p.playing), ui.view === 'chords' || !now.length ? held(c) : null, t, p.playing)
    const nx = song.chords.slice(ci + 1).find(x => x.name && x.label !== c?.label)
    if (ci !== shown || force) { shown = ci; drawSide(c, nx) }
    const bi = barIndex(song.bars, t)
    if (bi !== hb || force) {
      hb = bi; const st = picking().strokes.filter(x => x.bar === bi), run = picking().styles.find(x => bi >= x.first && bi <= x.last), s = sectAt(t)
      hand = handBar(song, st, bi)
      pat.replaceChildren(h('small', {}, 'Picking hand'), h('h3', {}, run ? STYLE[run.kind] : s.pattern.label), hand.svg, st.some(x => x.kind === 'strum' && !x.sure) ? h('p', {}, 'Pale arrows are suggested from the rhythm') : '')
      tl.svg.querySelectorAll('.blk').forEach(b => lit(b, +b.dataset.s === s.first))
    }
    for (const x of hand.parts) { const on = p.playing && t >= x.t - .02 && t < x.t + .16; lit(x.g, on); lit(x.text, on) }
    if (wait && nx) wait.style.transform = `scaleX(${Math.max(0, Math.min(1, 1 - (nx.start - t) / Math.max(.5, nx.start - (c?.start ?? t - 1))))})`
    wake()
  }
  let wait = null, neckMoving = false
  const nowBox = h('div', {class: 'chords'}), pat = h('div', {class: 'pat'})
  side.append(nowBox, pat)
  function drawSide(c, n) {
    const nm = x => ui.concert ? x.name : x.played, name = c?.name ? nm(c) : '–'
    wait = h('i')
    nowBox.replaceChildren(h('div', {class: 'now'}, h('div', {}, h('small', {}, 'Chord'), h('span', {class: 'cn' + (name.length > 4 ? ' long' : '')}, name), h('div', {class: 'as'}, c?.name && song.capo && !ui.concert ? `Sounds as ${c.name}` : '')), chordBox(held(c))),
      h('div', {class: 'next', style: 'margin-top:16px'}, ...(n ? [h('div', {}, h('small', {}, 'Next'), h('b', {}, nm(n)), h('div', {class: 'when'}, wait)), held(n) ? chordBox(held(n), true) : null].filter(Boolean) : [h('small', {}, 'Last chord of the song')])))
  }
  // Runs while something moves, then rests. Anything that changes the picture calls frame, which wakes it.
  const spin = now => { raf = 0; if (!dead) { if (p.playing || neckMoving) frame(false, false, smooth(now)); else wake() } }
  const wake = () => { if (!raf && !dead && (p.playing || p.starting || neckMoving)) raf = requestAnimationFrame(spin) }

  // ---------- input ----------
  score.addEventListener('click', e => {
    const n = e.target.closest?.('.n'), c = e.target.closest?.('.chord'), b = e.target.closest?.('.hit'), st = e.target.closest?.('.sect')
    const f = e.target.closest?.('[data-fold]')
    if (f) { const k = +f.dataset.fold, y = score.scrollTop; open.has(k) ? open.delete(k) : open.add(k); draw(); score.scrollTop = y; return }
    if (n) { for (const s of sys) { const f = s.nodes.find(x => x.g === n); if (f) return fixNote(f.n, f.g) } }
    if (c) return fixChord(c.dataset.chord, c)
    if (st) { const inp = h('input', {type: 'text', value: st.textContent, 'aria-label': 'Section name'}); return popover(st, [h('h3', {}, 'Name this section'), inp, h('div', {class: 'foot'}, h('span'), h('button', {class: 'btn main', onclick: () => fix({kind: 'section', first: +st.dataset.sect, label: inp.value})}, 'Save'))]) }
    if (b) {
      const s = sys.find(x => x.svg === b.ownerSVGElement), r = s.svg.getBoundingClientRect(), B = song.bars[+b.dataset.bar]
      const x = e.clientX - r.left; let best = B.start
      for (let q = 0; q <= 32; q++) { const t = B.start + (B.end - B.start) * q / 32; if (Math.abs(s.x(t) - x) < Math.abs(s.x(best) - x)) best = t }
      if (e.detail === 2 && ui.view === 'main' && ui.level === 'full') return addNote(s, e, best)
      if (e.detail === 1) go(best, true)              // the line stays put, so a second click lands on the same bar
    }
    const l = sheet.find(s => s.row && s.row.contains(e.target)); if (l) go(l.l.start - .05)
  })
  function addNote(s, e, t) {
    const y = e.clientY - s.svg.getBoundingClientRect().top; let str = 0
    for (let q = 0; q < 6; q++) if (Math.abs(s.yS(q) - y) < Math.abs(s.yS(str) - y)) str = q
    const f = h('input', {type: 'number', min: 0, max: 22, value: '', 'aria-label': 'Fret', placeholder: 'Fret'})
    const ok = () => f.value !== '' && fix({kind: 'add', part: part === 'all' ? 'main' : part, t, string: str, fret: +f.value})
    f.addEventListener('keydown', k => k.key === 'Enter' && ok())
    popover({getBoundingClientRect: () => ({left: e.clientX, top: e.clientY - 10, bottom: e.clientY + 10})}, [h('h3', {}, `Add a note on the ${['low E', 'A', 'D', 'G', 'B', 'high E'][str]} string`), f, h('div', {class: 'foot'}, h('span'), h('button', {class: 'btn main', onclick: ok}, 'Add'))])
  }
  const onkey = e => {
    if (e.target.closest?.('input:not([type=range]),textarea,select,.pop')) return
    const k = e.key
    if (k === ' ' && e.target.matches?.('button:focus-visible,a:focus-visible')) return   // reached with Tab: press it
    if ((e.ctrlKey || e.metaKey) && k.toLowerCase() === 'z') { e.preventDefault(); return fix({kind: 'undo'}) }
    if (e.ctrlKey || e.metaKey || e.altKey) return
    const map = {' ': toggle, ArrowLeft: () => e.shiftKey ? sect(-1) : bar(-1), ArrowRight: () => e.shiftKey ? sect(1) : bar(1), ArrowUp: () => speed(.05), ArrowDown: () => speed(-.05), PageUp: () => sect(-1), PageDown: () => sect(1),
      '[': () => { a = song.bars[barIndex(song.bars, p.time)].start; toast('Loop starts at bar ' + (barIndex(song.bars, p.time) + 1) + '. Press ] at the end.') },
      ']': () => { const b = song.bars[barIndex(song.bars, p.time)].end; if (a !== null && b > a) setLoop([a, b]); else toast('Press [ at the first bar of the loop, then ] at the last.') },
      n: () => { const t = p.time + .02, s = sys.find(s => { if (s.end <= t) return false; s.fill(); return s.nodes.some(x => x.n.key && x.n.off > t) }); const x = s?.nodes.filter(x => x.n.key && x.n.off > t).sort((x, y) => x.n.t - y.n.t)[0]; if (x) fixNote(x.n, x.g); else toast('Open the Guitar part view to fix notes.') },
      h: () => { const c = song.chords.find(c => c.name && c.end > p.time + .02); if (c) fixChord(c.start.toFixed(2), score.querySelector(`[data-chord="${c.start.toFixed(2)}"]`) || top.querySelector('.more')) },
      l: toggleLoop, r: toggleRamp, c: () => cntB.click(), m: () => setVol('guitar', p.vol.guitar ? 0 : 1),
      s: () => { const solo = p.vol.vocals || p.vol.drums; for (const x of ['vocals', 'bass', 'drums', 'rest']) setVol(x, solo ? 0 : 1); setVol('guitar', 1) },
      1: () => view('main'), 2: () => view('finger'), 3: () => view('chords'), e: () => { ui.level = ui.level === 'easy' ? 'full' : 'easy'; save(); segs[1].sync(); draw() }, '?': () => help(top.querySelector('.more'))}
    const f = map[k] || map[k.toLowerCase()]
    if (f) { if (e.target.type === 'range' && k.startsWith('Arrow')) return; if (e.target.tagName === 'BUTTON' && k === ' ') e.target.blur(); e.preventDefault(); f() }
  }
  const view = k => { ui.view = k; save(); segs[1].classList.toggle('gone', k === 'chords'); segs.forEach(x => x.sync()); draw(); score.classList.remove('in'); void score.offsetWidth; score.classList.add('in') }
  const draft = song.draft, chip = h('div', {class: 'chip', role: 'status'}, 'Quick draft')
  if (draft) root.append(chip)
  let rz; const onsize = () => { clearTimeout(rz); rz = setTimeout(() => { segs.forEach(x => x.sync()); draw() }, 150) }
  async function watch() {
    const s = await api(`/songs/${id}/status`).catch(() => null)
    if (dead) return
    const busy = !s || ['working', 'queued', 'fetching'].includes(s.state)
    if (draft && s) {
      const m = s.eta ? Math.max(1, Math.round(s.eta / 60)) : 0
      chip.textContent = !busy ? 'Quick draft' : m ? `Quick draft, full version in about ${m} min` : 'Quick draft, full version on its way'
    }
    if (busy) return setTimeout(watch, 4000)
    if (s.error) return toast(draft ? 'The full listen stopped early, so this is still the draft. Choose Try again on the home page.' : s.error)
    root.querySelector('.notice')?.remove()
    const show = async () => {
      if (saving) return
      if (draft) { sessionStorage.setItem('ws.new', id); return location.reload() }            // the sound was replaced too; the page comes back at the same bar
      try { song = await api('/songs/' + id) } catch (x) { return toast(x.message) }
      if (!song.parts.some(q => q.id === part)) part = 'main'      // the left and right guitars come a little later
      note.remove(); drawTop(); draw()
      api(`/songs/${id}/status`).then(s => s.sides && sides(), () => {})
      const n = song.lost_fixes?.length ?? song.lost_fixes
      if (n) toast(`${n} of your fixes no longer matched a note and were left out.`)
    }
    const note = h('div', {class: 'notice', role: 'status'}, draft ? 'The full version of this song is ready.' : 'A new version of this song is ready.', h('button', {class: 'btn', onclick: show}, 'Show it'), h('button', {class: 'link', onclick: () => note.remove()}, 'Later'))
    root.append(note)                                  // takes no focus: Space and foot pedals keep working
  }

  // The tab is readable at once. The sound arrives a few seconds later, and Play pressed early starts it then.
  p.duration = song.duration || song.bars.at(-1).end
  pp.classList.add('wait'); pp.setAttribute('aria-label', 'Play, sound still loading')
  more_ = q => pp.style.setProperty('--q', q)
  sound.then(() => {
    if (dead) return
    pp.classList.remove('wait', 'want'); glyph(false)
    if (want) toggle()
  }, x => { if (!dead) { pp.classList.remove('wait', 'want'); pp.disabled = true; p.failed = true; toast('The sound could not be opened, so only the tab is shown. ' + (x.message || '')) } })
  // Put the page up first, then draw: the tab needs to know how wide it is.
  await swap(root)
  if (!here()) { dead = true; p.close(); return }
  if (p.pos >= p.duration - 5) p.pos = 0
  drawTop(); draw(); score.classList.add('in')
  if (song.notice) toast(song.notice)
  else if (song.setup_open && !store.get('setup', {})[id]) ask()
  if (sessionStorage.getItem('ws.new') === id) { sessionStorage.removeItem('ws.new'); const n = song.lost_fixes?.length ?? song.lost_fixes; if (n) toast(`${n} of your fixes no longer matched a note and were left out.`) }
  // The left and right guitars are written after the song opens. They join it quietly.
  async function sides() {
    const s = await api(`/songs/${id}/status`).catch(() => null)
    if (dead) return
    if (!s || s.sides || saving) return setTimeout(sides, 4000)
    if (s.state !== 'ready') return watch()
    try { const next = await api('/songs/' + id); if (dead) return; if (next.parts.length > song.parts.length) { song = next; drawTop(); draw(); toast('The left and right guitars are ready to show.') } } catch { }
  }
  addEventListener('keydown', onkey); addEventListener('resize', onsize)
  window.__ws = {p, get song() { return song }, get sys() { return sys }}
  api(`/songs/${id}/status`).then(s => ['working', 'queued'].includes(s.state) ? watch() : s.sides && sides(), () => {})
  const keep = () => { const b = barIndex(song.bars, p.time); store.set('last', {id, t: song.bars[b].start, bar: b + 1, section: sectAt(p.time).label}) }
  addEventListener('pagehide', keep)
  return () => { keep(); removeEventListener('pagehide', keep); dead = true; seen.disconnect(); cancelAnimationFrame(raf); p.close(); removeEventListener('keydown', onkey); removeEventListener('resize', onsize) }
}
