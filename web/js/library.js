import {app, api, h, toast, theme, popover, closePop, store, swap, DEMO} from './app.js'
import {icon} from './icons.js'
import {stage, REST} from './strings.js'
import {excerpt, UNSURE} from './draw.js'
import {clip} from './sound.js'
import {finishOf, wear} from './finish.js'

const mins = s => s ? `${Math.floor(s / 60)}:${String(Math.round(s % 60)).padStart(2, '0')}` : ''
const sure = r => !r.bars ? '' : r.unsure > r.bars / 2 ? 'Rough draft, check by ear' : r.unsure ? `${r.unsure} of ${r.bars} bars to check by ear` : r.check ? `${r.check} ${r.check === 1 ? 'note' : 'notes'} to check by ear` : 'Every note heard clearly'
const WORK = ['working', 'queued', 'fetching']
// A song with no picture gets six strings in its guitar finish.
const strung = id => { const [, d] = finishOf(id), i = document.createElement('i'); i.className = 'strung'; i.style.setProperty('--c', d); i.append(...Array.from({length: 6}, () => document.createElement('b'))); return i }
export const art = (s, cls = 'art') => h('div', {class: cls}, s.youtube ? h('img', {src: `https://i.ytimg.com/vi/${s.youtube}/mqdefault.jpg`, alt: '', loading: 'lazy', referrerpolicy: 'no-referrer', onerror: e => e.target.remove()}) : strung(s.id))
const left = s => s >= 90 ? `about ${Math.round(s / 60)} min left` : `about ${Math.max(5, Math.round(s / 5) * 5)} seconds left`

const head = page => {
  const mark = document.createElement('span'); mark.innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"><path d="M2 6h20M2 18h20"/><path d="M2 12q5-6 10 0t10 0" stroke-width="2.2"/></svg>'
  const tb = h('button', {class: 'ico', 'aria-label': 'Light or dark', onclick: () => { theme(document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark'); face() }}), face = () => tb.replaceChildren(icon(document.documentElement.dataset.theme === 'dark' ? 'sun' : 'moon'))
  face()
  return h('header', {class: 'nav'}, h('a', {href: '#/', class: 'brand'}, mark.firstChild, 'Woodshed'),
    h('nav', {}, h('a', {href: '#/progress', 'aria-current': page === 'progress' ? 'page' : null}, 'Accuracy'), tb))
}

const credit = () => h('section', {class: 'about wrap'}, h('h2', {}, 'About these recordings'),
  h('p', {class: 'hint'}, 'They come from ', h('a', {href: 'https://guitarset.weebly.com/'}, 'GuitarSet'), ' by Xi, Bittner, Pauwels, Ye and Bello, used under ', h('a', {href: 'https://creativecommons.org/licenses/by/4.0/'}, 'CC BY 4.0'), '. For each one, a player’s chords and solo were mixed together, cut to the same length, and passed through Woodshed’s instrument separation. They hold only guitar, so there are no lyrics and no other instruments to turn up or down.'),
  h('p', {class: 'hint'}, 'Style and key in the names are GuitarSet’s. The tab, chords and key in the player are what Woodshed heard, mistakes included. The tuning starts at standard with no capo, which is how they were played.'),
  h('p', {class: 'hint'}, 'Changes you make last until you close or reload the page. Licences: ', ...[['Instrument-Sans-OFL', 'Instrument Sans'], ['Lucide-ISC', 'Lucide icons'], ['Signalsmith-Stretch-MIT', 'Signalsmith Stretch']].flatMap(([f, n], i) => [i ? ', ' : '', h('a', {href: `licenses/${f}.txt`}, n)]), '.'))

export async function library() {
  document.title = 'Woodshed'
  let timer, dead = false, strings
  const input = h('input', {type: 'text', placeholder: 'YouTube link, Spotify link or song name', 'aria-label': 'Song link or name', autocomplete: 'off', spellcheck: 'false'})
  const go = h('button', {class: 'btn main'}, 'Get the tab')
  const file = h('input', {type: 'file', accept: 'audio/*,video/*', hidden: true, onchange: () => file.files[0] && send(file.files[0])})
  const err = h('p', {class: 'hint err', role: 'alert', hidden: true}), picks = h('div', {class: 'picks in', hidden: true}), list = h('section', {class: 'list wrap'})
  const fail = m => { err.textContent = m; err.hidden = !m }
  const busy = b => { go.disabled = b; go.textContent = b ? 'Looking' : 'Get the tab' }
  async function add(youtube, title) {
    const r = await api('/songs', 'POST', {youtube, title: title || ''})
    picks.hidden = true; input.value = ''
    if (r.existing) location.hash = '#/song/' + r.id
    else { toast('Listening. You can open the first draft as soon as it is ready.'); refresh().then(() => list.scrollIntoView({behavior: 'smooth', block: 'nearest'})) }
  }
  async function submit(e) {
    e.preventDefault(); fail(''); picks.hidden = true
    if (!input.value.trim()) return input.focus()
    busy(true)
    try {
      const r = await api('/resolve', 'POST', {text: input.value})
      if (r.kind === 'youtube') await add(r.id)
      else if (r.kind === 'choose') {
        if (!r.options.length) throw new Error('No recordings found. Try adding the artist name.')
        picks.replaceChildren(h('p', {class: 'hint'}, `Which recording of “${r.query}”? The studio version is easiest to hear.`),
          ...r.options.map(o => h('button', {class: 'pick', onclick: () => add(o.id, o.title).catch(x => fail(x.message))}, h('img', {src: o.thumb, alt: '', loading: 'lazy'}), h('span', {}, o.title, h('small', {}, o.channel)), h('span', {class: 'num meta'}, mins(o.duration)))))
        picks.hidden = false
      } else throw new Error('Drop the file onto this page instead of pasting its path.')
    } catch (x) { fail(x.message) }
    busy(false)
  }
  async function send(f) {
    fail(''); const d = new FormData(); d.append('file', f); toast('Reading ' + f.name)
    try { const r = await api('/upload', 'POST', d); if (r.existing) location.hash = '#/song/' + r.id; else refresh() } catch (x) { fail(x.message) }
    file.value = ''
  }
  function progress(st) {
    const n = st.steps || 7, k = (st.step || 1) - 1, part = st.state === 'queued' ? 0 : st.of ? st.done / st.of : .5
    return h('div', {class: 'steps', role: 'progressbar', 'aria-valuemin': 0, 'aria-valuemax': n, 'aria-valuenow': k}, ...Array.from({length: n}, (_, i) => h('i', {style: `--f:${i < k ? 1 : i === k ? part : 0}`})))
  }
  function row(s, i) {
    const st = s.status || {}, work = WORK.includes(st.state), [, rd, rl] = finishOf(s.id)
    const eta = st.eta ?? st.left, label = st.state === 'queued' ? 'Waiting its turn' : st.state === 'fetching' ? 'Getting the audio' : (s.draft ? 'Draft ready, still improving' : st.label) + (eta ? `, ${left(eta)}` : '')
    const mid = work ? h('div', {class: 'meta state num'}, label, progress(st))
      : st.state === 'failed' && !s.ready ? h('div', {class: 'meta state'}, h('span', {class: 'err'}, st.error || 'That did not work.'), ' ', h('button', {class: 'link', onclick: () => api(`/songs/${s.id}/retry`, 'POST').then(refresh, x => toast(x.message))}, 'Try again'))
        : h('div', {class: 'meta state num'}, s.draft ? ['Only the quick draft is ready. The full listen stopped early. ', h('button', {class: 'link', onclick: () => api(`/songs/${s.id}/retry`, 'POST').then(refresh, x => toast(x.message))}, 'Try again')] : st.state === 'failed' ? 'The last listen did not finish. This is the earlier version.' : sure(s))
    const pic = art(s)
    const open = () => { document.querySelectorAll('.art').forEach(a => a.style.viewTransitionName = ''); pic.style.viewTransitionName = 'art'; location.hash = '#/song/' + s.id }
    return h('div', {class: 'row in' + (s.ready ? ' ready' : ''), style: `--rd:${rd};--rl:${rl};--k:${Math.min(i, 6)}`}, pic,
      h('div', {style: 'min-width:0'}, s.ready ? h('button', {class: 't', onclick: open}, s.title) : h('span', {class: 't', style: 'display:block'}, s.title), h('small', {}, s.artist || (s.ready ? '' : 'New song'))), mid,
      h('div', {class: 'meta hide num'}, s.tuning ? h('span', {}, `${s.tuning}${s.capo ? `, capo ${s.capo}` : ''}`, h('br'), `${s.key}, ${Math.round(s.bpm)} bpm`) : mins(s.duration)),
      DEMO ? null : h('button', {class: 'ico', 'aria-label': 'Remove ' + s.title, onclick: e => popover(e.currentTarget, [h('h3', {}, 'Remove this song?'), h('p', {}, 'It moves to the trash folder inside Woodshed’s data folder, with your fixes.'),
        h('div', {class: 'foot'}, h('button', {class: 'btn', onclick: closePop}, 'Keep it'), h('button', {class: 'btn main', onclick: () => { closePop(); api('/songs/' + s.id, 'DELETE').then(refresh, x => toast(x.message)) }}, 'Remove'))])}, icon('trash')))
  }
  let shown = '', offline = false, first = true
  async function refresh() {
    clearTimeout(timer); if (dead) return
    try {
      const s = await api('/songs'), sig = JSON.stringify(s)
      if (offline) { offline = false; fail('') }
      if (sig !== shown) {
        shown = sig; paint(s)
        if (!first) list.querySelectorAll('.in').forEach(e => e.classList.remove('in'))
        if (first) { const l = store.get('last', {}), x = s.find(q => q.ready && q.id === l.id) || s.find(q => q.ready); demo(x); if (x && (!DEMO || x.id === l.id)) resume(x, x.id === l.id ? l : {}) }
        first = false
      }
      timer = setTimeout(refresh, s.some(x => WORK.includes(x.status?.state)) ? 1500 : 8000)
    } catch (x) { offline = true; fail(x.message); timer = setTimeout(refresh, 4000) }
  }
  // Only the rows that changed are replaced, and the one in use keeps its place, so nothing slips from under a click or a Tab.
  const rows = new Map(), title = h('h2', {}, DEMO ? 'Open a recording' : 'Your songs'), tell = DEMO && h('p', {class: 'hint', style: 'margin:0 0 12px'}, 'These four open in the real player. Your own songs need the full version, which runs on your computer.'), none = h('p', {class: 'hint'}, 'Your songs appear here once they have been listened to.')
  function paint(s) {
    const next = s.map((x, i) => {
      const sig = JSON.stringify(x), core = JSON.stringify({...x, status: 0, draft: 0}), old = rows.get(x.id)
      if (old?.sig === sig) return old.e
      const e = row(x, i)
      if (old) {
        const at = [...old.e.querySelectorAll('button')].indexOf(document.activeElement)
        const a = old.e.querySelector('.state'), b = e.querySelector('.state')
        if (old.core === core && a && b) { a.replaceWith(b); old.sig = sig; return old.e }     // only its progress moved
        old.e.replaceWith(e); if (at >= 0) e.querySelectorAll('button')[at]?.focus()
      }
      rows.set(x.id, {sig, core, e}); return e
    })
    for (const k of [...rows.keys()]) if (!s.some(x => x.id === k)) rows.delete(k)
    const want = [title, ...(tell ? [tell] : []), ...(next.length ? next : [none])]
    if (want.length !== list.children.length || want.some((e, i) => list.children[i] !== e)) list.replaceChildren(...want)
  }
  const again = h('div', {class: 'again'})
  const cv = h('canvas', {'aria-hidden': 'true'}), cap = h('div', {class: 'cap wrap'})
  // The song practised last, one click away from the bar it was left at.
  function resume(s, l) {
    const pic = art(s, 'art big')
    again.replaceChildren(h('a', {class: 'card in', style: '--k:2', href: '#/song/' + s.id, onclick: () => { document.querySelectorAll('.art').forEach(a => a.style.viewTransitionName = ''); pic.style.viewTransitionName = 'art' }}, pic,
      h('span', {class: 'line'}, h('span', {}, h('b', {}, s.title), h('small', {class: 'num'}, l.bar > 1 ? `Continue at ${l.section ? l.section.toLowerCase() + ', ' : ''}bar ${l.bar}` : 'Start from the top')), icon('arrow'))))
  }
  // A few real bars, playable before anything is opened: the tab, the sound and the neck run on one clock.
  let ac, src = null, began = 0, redraw = null
  function sample(song, riff) {
    const box = h('div', {class: 'bars', 'aria-hidden': 'true'}), chord = h('b', {class: 'num'}), glyph = on => on ? '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 4h4v16H6zM14 4h4v16h-4z"/></svg>' : '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M7 4l14 8-14 8z"/></svg>'
    const face = h('span', {class: 'g'}), word = h('span', {}, 'Play this'), b = h('button', {class: 'btn main hear', onclick: () => src ? stop() : start()}, face, word)
    const show = on => { face.innerHTML = glyph(on); word.textContent = on ? 'Pause' : 'Play this' }
    show(false)
    const len = riff.end - riff.start, first = riff.bar - 1, final = first + riff.bars - 1, N = song.versions.main.full, doubt = N.find(n => n.bar >= first && n.bar <= final && n.conf < UNSURE)
    let at = [], was = 0
    const draw = () => { const w = box.clientWidth; if (!w || w === was) return; was = w; at = excerpt(song, N, first, final, w, w < 640 ? 1 : 2); box.replaceChildren(...at.map(s => s.svg)) }
    const set = (e, on) => { if (e._on !== on) { e._on = on; e.classList.toggle('on', on) } }
    const each = t => {
      for (const s of at) {
        const here = t >= s.start && t < s.end; set(s.cur, here); if (here) s.cur.style.transform = `translateX(${s.x(t)}px)`
        for (const {n, g} of s.nodes) set(g, t >= n.t - .01 && t < n.t + Math.max(.12, Math.min(n.d, .6)))
        for (const {c, e} of s.names) set(e, t >= c.start - .02 && t < c.end - .02)
      }
      const c = song.chords.find(c => t >= c.start - .02 && t < c.end - .02); if (c?.name && chord.textContent !== c.played) chord.textContent = c.played
    }
    function stop() { try { src.stop() } catch {} src = null; show(false); strings.restart() }
    async function start() {
      b.disabled = true
      try {
        ac ??= new AudioContext({sampleRate: 48000}); await ac.resume()
        const got = await clip(song.id, riff.start, riff.end, ac); if (dead) return
        const n = got[0].length, buf = ac.createBuffer(2, n + REST * 48000, 48000), f = 1200
        got.forEach((g, i) => { const d = buf.getChannelData(i); d.set(g); for (let k = 0; k < f; k++) { d[k] *= k / f; d[n - 1 - k] *= k / f } })
        src = ac.createBufferSource(); src.buffer = buf; src.loop = true; src.connect(ac.destination); began = ac.currentTime + .05; src.start(began)
        show(true); strings.restart()
      } catch (x) { toast(x.message) }
      b.disabled = false
    }
    strings.drive(() => src ? Math.max(0, ac.currentTime - began - (ac.outputLatency || ac.baseLatency || 0)) % (len + REST) : null, each)
    taste.replaceChildren(h('div', {class: 'bar4'}, b, h('span', {class: 'what'}, h('b', {}, song.title), h('small', {}, `Bars ${riff.bar} to ${final + 1}, as Woodshed wrote them down`)), h('span', {class: 'ch'}, h('small', {}, 'Chord'), chord),
      h('a', {class: 'btn', href: '#/song/' + song.id}, 'Open in the player', icon('arrow'))), box, doubt ? h('p', {class: 'key'}, h('b', {class: 'num'}, `(${doubt.fret})`), 'In brackets: not sure, check by ear') : '')
    redraw = draw; draw(); each(riff.start)
  }
  const taste = h('div', {class: 'taste in', style: '--k:2'}), resized = () => redraw?.()
  addEventListener('resize', resized)
  async function demo(s) {
    let song = null
    if (s) { wear(s.id); song = await api('/songs/' + s.id).catch(() => null) }
    if (dead) return
    const riff = song && strings.play(song, innerWidth < 700 ? 2 : 4)
    if (riff) sample(song, riff)
    cap.replaceChildren(h('span', {}, riff ? 'The same bars on the neck' : 'Six strings, waiting for a song'), h('span', {}, 'Drag across the strings to strum'))
  }
  const root = h('div', {class: 'home'}, head(), h('main', {}, h('section', {class: 'hero'}, h('div', {class: 'wrap split'}, h('div', {},
    h('h1', {class: 'in'}, 'Give it a recording, get tab you can play'),
    ...(DEMO ? [h('p', {class: 'lead in', style: '--k:1'}, 'Woodshed listens to a song, works out where your hands go, and puts brackets around the notes it is not sure of.'), err]
      : [h('form', {class: 'add in', style: '--k:1', onsubmit: submit}, input, go),
        h('p', {class: 'hint in', style: '--k:2'}, 'Or drop an audio file here, or ', h('button', {class: 'link', type: 'button', onclick: () => file.click()}, 'choose one')), file, err])), DEMO ? h('div', {class: 'side2 in', style: '--k:1'}, h('p', {class: 'hint'}, 'This demo has four recordings to open. Your own songs need the full version, which runs on your computer.'), h('a', {class: 'link', href: 'https://github.com/venatius/woodshed'}, 'See how it was built'), again) : again), h('div', {class: 'wrap'}, picks, taste),
    h('div', {class: 'neckline in', style: '--k:3'}, cv, cap)), list, DEMO && credit()))
  const over = e => { e.preventDefault(); root.classList.add('drag') }, out = e => { if (!e.relatedTarget) root.classList.remove('drag') }
  const drop = e => { e.preventDefault(); root.classList.remove('drag'); const f = e.dataTransfer.files[0]; if (f) send(f) }
  if (!DEMO) addEventListener('dragover', over), addEventListener('dragleave', out), addEventListener('drop', drop)
  await swap(root); strings = stage(cv); refresh()
  return () => { dead = true; ac?.close(); removeEventListener('resize', resized); strings?.close(); clearTimeout(timer); removeEventListener('dragover', over); removeEventListener('dragleave', out); removeEventListener('drop', drop) }
}

export async function progressPage(here = () => true) {
  document.title = 'Accuracy, Woodshed'
  const r = await api('/progress').catch(x => ({error: x.message}))
  if (!here()) return
  if (r.error) { swap(h('div', {class: 'home'}, head('progress'), h('p', {class: 'wrap err'}, r.error))); return }
  const pct = v => v == null ? '' : Math.round(v * 100) + '%'
  const names = {note: 'Notes moved or removed', missed: 'Notes added', chord: 'Chords renamed', shape: 'Chord shapes chosen', setup: 'Tuning or capo changed'}
  const fixes = Object.entries(r.corrections)
  await swap(h('div', {class: 'home'}, head('progress'), h('main', {class: 'wrap prog'}, h('h1', {}, 'How accurate it is'),
    h('section', {}, h('h2', {}, 'What to expect'), h('p', {class: 'hint', style: 'margin:0 0 16px'}, 'Measured on 29 December 2026 with GuitarSet, real guitar recordings where the right string and fret of every note is known. The players were not used to tune the app.'),
      h('table', {class: 'marks'}, ...[
        ['One guitar', 'Right notes', .9], ['One guitar, tuning set by you', 'Right string and fret', .83], ['One guitar, tuning guessed', 'Right string and fret', .69],
        ['One guitar taken out of a full band', 'Right notes', .92], ['Two guitars at once', 'Lead notes kept in the tab', .66]].map(([a, b, v]) => h('tr', {}, h('td', {}, a), h('td', {}, b), h('td', {class: 'gauge'}, h('i', {style: `--v:${v}`})), h('td', {class: 'n'}, pct(v))))),
      h('p', {class: 'hint', style: 'margin:16px 0 0'}, 'These are clean recordings and small tests: ten, eleven and four pieces. The band test uses other recordings, where the guitar alone scores 93%. A real record with distortion and layered guitars is harder, so trust the brackets and your ears. Every score counts both missed and extra notes, except the last one, which counts only missed notes.')),
    h('section', {}, h('h2', {}, 'Test scores over time'), h('p', {class: 'hint', style: 'margin:0 0 16px'}, 'One clean guitar with the tuning already set.'),
      r.bench.length ? h('table', {}, h('tr', {}, h('th', {}, 'Date'), h('th', {}, 'What changed'), h('th', {class: 'n'}, 'Right notes'), h('th', {class: 'n'}, 'Right string and fret')),
        ...r.bench.map(b => h('tr', {}, h('td', {class: 'num'}, b.date), h('td', {}, b.note), h('td', {class: 'n'}, pct(b.notes)), h('td', {class: 'n'}, pct(b.fretting))))) : h('p', {class: 'hint'}, 'No test runs yet.')),
    ...(DEMO ? [] : [h('section', {}, h('h2', {}, 'What you have taught it'), fixes.length ? h('table', {}, ...fixes.map(([k, v]) => h('tr', {}, h('td', {}, names[k] || k), h('td', {class: 'n'}, v)))) : h('p', {class: 'hint'}, 'No fixes yet. Click any note or chord in a song to correct it.')),
    DEMO ? '' : h('section', {}, h('h2', {}, 'Suggested upgrades'), h('p', {class: 'hint', style: 'margin:0 0 16px'}, 'Woodshed never changes its own code. Copy a suggestion if you want it made.'),
      ...(r.suggestions.length ? r.suggestions.map(t => h('div', {class: 'tip'}, h('b', {}, t.title), h('span', {}, t.why), h('button', {class: 'btn', onclick: () => navigator.clipboard.writeText(`${t.title}. ${t.why} ${t.change} Keep the change only if the test score goes up.`).then(() => toast('Copied'))}, 'Copy suggestion'))) : [h('p', {class: 'hint'}, 'None yet. They appear once your fixes show a pattern.')]))]))))
}
