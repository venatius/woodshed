// The online demo: what the server would answer, worked out in the page from files made by tools/build_demo.py.
// Loaded only when index.html says this is the demo. Fixes last until the page is closed.
const need = what => { throw new Error(`${what} needs the full version of Woodshed, which runs on a computer.`) }
const kept = new Map(), fixes = {}
const file = p => { if (!kept.has(p)) kept.set(p, fetch('data/' + p).then(r => { if (!r.ok) throw 0; return r.json() }).catch(() => { kept.delete(p); throw new Error('The demo could not load that. Check your internet connection and try again.') })); return kept.get(p) }
const near = (a, b) => Math.abs(a - b) < .06
const each = (song, key) => Object.values(song.versions).flatMap(v => Object.values(v)).flatMap(l => l.filter(n => n.key === key))

async function rebuild(row) {
  const list = fixes[row.id] ??= [], last = k => list.findLast(b => b.kind === k)
  const at = row.setups.findIndex(s => s.tuning === (last('setup')?.tuning ?? row.tuning) && s.capo === (last('setup')?.capo ?? row.capo))
  const song = structuredClone(await file(`${row.id}/${at}-${last('sub')?.sub ?? row.sub}.json`))
  for (const b of list) apply(song, b)
  return song
}
// The same pitch in the setup on screen: where it was put, or the lowest free fret once the tuning has changed.
function place(song, b, t, self) {
  const open = song.tuning.strings.map(m => m + song.capo), max = 22 - song.capo
  const taken = s => song.versions.main.full.some(n => n.key !== self && n.string === s && near(n.t, t))
  if (b.setup === song.tuning.name + song.capo) return {string: b.string, fret: b.fret}
  return open.map((m, s) => ({string: s, fret: b.midi - m})).filter(p => p.fret >= 0 && p.fret <= max && !taken(p.string)).sort((x, y) => x.fret - y.fret)[0]
}
function apply(song, b) {
  if (b.kind === 'note') {
    if (b.delete) { for (const v of Object.values(song.versions)) for (const l in v) v[l] = v[l].filter(n => n.key !== b.key); return }
    for (const n of each(song, b.key)) {
      n.fixed = true; n.conf = 1
      if ('tech' in b) { delete n.tech; delete n.bend; if (b.tech) n.tech = b.tech; if (b.tech === 'bend') n.bend = 2 } else { const p = place(song, b, n.t, b.key); if (p) Object.assign(n, p, {midi: b.midi}) }
    }
  } else if (b.kind === 'add') {
    const p = place(song, b, b.t), i = Math.max(0, song.bars.findLastIndex(x => x.start <= b.t + .03)), bar = song.bars[i], beats = [...bar.beats, bar.end]; if (!p) return
    const k = Math.max(0, bar.beats.findLastIndex(x => x <= b.t + .03)), slot = Math.min(bar.beats.length * song.sub - 1, Math.max(0, Math.round((k + (b.t - beats[k]) / (beats[k + 1] - beats[k])) * song.sub)))
    const n = {t: b.t, d: .3, midi: b.midi, vel: 90, conf: 1, fixed: true, added: true, key: `main:${b.t.toFixed(2)}:${b.midi}`, id: 'x' + b.t, bar: i, slot, ...p}
    for (const v of ['main', 'all']) song.versions[v]?.full.push({...n})
  } else if (b.kind === 'chord') {
    const to = named(song, b.label)
    for (const c of song.chords) if (b.everywhere ? c.label === b.was : near(c.start, b.start)) Object.assign(c, to, {fixed: true})
  } else if (b.kind === 'shape') { if (b.setup === song.tuning.name + song.capo) for (const c of song.chords) if (c.label === b.label) c.shape = b.shape }
  else if (b.kind === 'section') { const s = song.sections.find(s => s.first === b.first); if (s) s.label = b.label }
  else if (b.kind === 'bar_ok') song.bar_conf[b.bar] = 1
}
const named = (song, name) => { const c = song.chords.find(c => c.name?.toLowerCase() === name.trim().toLowerCase()); return c && {label: c.label, name: c.name, played: c.played, shape: c.shape, alts: c.alts} }

async function fix(row, b) {
  const list = fixes[row.id] ??= []
  if (b.kind === 'undo') { if (!list.length) throw new Error('Nothing to undo.'); list.pop(); return rebuild(row) }
  const song = await rebuild(row), setup = song.tuning.name + song.capo
  b = {...b, setup}
  if (b.kind === 'setup') { if (!row.setups.some(s => s.tuning === b.tuning && s.capo === b.capo)) throw new Error('The demo has only the setups shown as buttons. The full version, which runs on a computer, can use any tuning and capo.') }
  else if (b.kind === 'add' || (b.kind === 'note' && 'string' in b)) {
    if (!Number.isInteger(b.fret) || b.fret < 0 || b.fret > 22 - song.capo) throw new Error(`With this capo the frets go from 0 to ${22 - song.capo}.`)
    const t = b.t ?? each(song, b.key)[0]?.t
    if (song.versions.main.full.some(n => n.key !== b.key && n.string === b.string && near(n.t, t))) throw new Error('Another note is already on that string at the same moment.')
    b.midi = song.tuning.strings[b.string] + song.capo + b.fret
  } else if (b.kind === 'chord') {
    if (!named(song, b.label)) throw new Error('The demo knows only the chords already in this recording. Any other chord needs the full version, which runs on a computer.')
    b.was = song.chords.find(c => near(c.start, b.start))?.label
  } else if (b.kind === 'shape') b.shape = (await shapes(row.id, b.label, song.tuning.name, song.capo)).find(s => String(s.frets) === String(b.frets))
  else if (b.kind === 'section') b.label = String(b.label).slice(0, 40)
  else if (!['note', 'sub', 'bar_ok'].includes(b.kind)) need('That')
  list.push(b)
  try { return await rebuild(row) } catch (x) { list.pop(); throw x }
}
const shapes = async (id, label, tuning, capo) => (await file(id + '/shapes.json'))[`${tuning}|${capo}|${label}`] || []

let open
export async function api(path, method = 'GET', body) {
  const [, a, id, act] = path.split('?')[0].split('/')
  if (a === 'progress') return file('progress.json')
  if (a === 'shapes') { const q = new URLSearchParams(path.split('?')[1]); return {shapes: await shapes(open, q.get('label'), q.get('tuning'), q.get('capo'))} }
  if (a !== 'songs' || (!id && method !== 'GET')) need('Adding a song')
  const rows = await file('songs.json')
  if (!id) return rows
  const row = rows.find(r => r.id === id); if (!row) throw new Error('That recording is not in this demo.')
  if (!act && method === 'GET') { open = id; return rebuild(row) }
  if (act === 'status') return {state: 'ready'}
  if (act === 'fix') return fix(row, body)
  need({redo: 'Listening again', meta: 'Changing the name or looking up lyrics', compare: 'Comparing with a tab', video: 'Watching the hands in a video'}[act] || 'That')
}
