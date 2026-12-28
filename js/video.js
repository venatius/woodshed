// Watching both hands in a video. The app finds the neck itself; marking its corners is only for videos where it cannot.
import {api, h, popover, toast} from './app.js'

const STEPS = ['the nut, on the thickest string', 'fret 12, on the thickest string', 'fret 12, on the thinnest string', 'the nut, on the thinnest string']

let round = 0
export async function videoPanel({id, anchor, song, fix, reload, alive}) {
  const mine = ++round
  const body = h('div'), path = `/songs/${id}/video`
  const open = () => body.isConnected && !document.getElementById('pop').hidden
  popover(anchor, [h('h3', {}, 'Watch the hands in a video'), body], true)
  const show = (...x) => body.replaceChildren(...x.filter(Boolean))
  const say = t => h('p', {}, t)

  function ask(problem) {
    const link = h('input', {type: 'text', placeholder: 'YouTube link to a lesson, cover or live video', 'aria-label': 'Video link'})
    const own = song().youtube
    const get = async l => { try { await api(path, 'POST', {link: l}); poll() } catch (x) { ask(x.message) } }
    show(say('Paste a video of someone playing this song. Woodshed finds the guitar neck, follows both hands, and moves the tab to where they really play. It works best when the camera stays still and the whole neck is in view.'),
      problem ? h('p', {class: 'err', role: 'alert'}, problem) : null, link,
      h('div', {class: 'foot'}, own ? h('button', {class: 'link', onclick: () => get('')}, "Use this song's own video") : h('span'),
        h('button', {class: 'btn main', onclick: () => link.value.trim() ? get(link.value) : link.focus()}, 'Watch the hands')))
  }

  function mark(about, note) {
    let t = Math.min(20, (about?.duration || 60) / 4), pts = [], kept = []
    const img = h('img', {alt: 'Frame from the video', draggable: 'false'}), dots = h('div'), pic = h('div', {class: 'vid'}, img, dots), todo = h('p', {'aria-live': 'polite'})
    const go = h('button', {class: 'btn main', disabled: true, onclick: async () => { try { await api(path + '/marks', 'POST', {marks: [...kept, {t, corners: pts}]}); poll() } catch (x) { toast(x.message) } }}, 'Watch the hands')
    const more = h('button', {class: 'link', hidden: true, title: 'For videos that cut between cameras', onclick: () => { kept.push({t, corners: pts}); toast('Angle kept. Slide to a moment from the other camera.'); load() }}, 'Add another camera angle')
    const draw = () => {
      todo.textContent = pts.length < 4 ? `Click ${STEPS[pts.length]} (${pts.length + 1} of 4).` : 'The lines should sit on the frets. If they do not, start again.'
      go.disabled = pts.length < 4; more.hidden = pts.length < 4 || kept.length > 4
      dots.replaceChildren(...pts.map(([x, y], i) => h('span', {class: 'dot', style: `left:${x * 100}%;top:${y * 100}%`}, i + 1)))
    }
    const src = c => `/api${path}/frame?t=${t.toFixed(2)}` + (c ? '&corners=' + c.map(v => v.toFixed(4)) : '')
    const load = () => { img.src = src(); pts = []; draw() }
    img.addEventListener('click', e => { if (pts.length >= 4) return; const r = img.getBoundingClientRect(); pts.push([(e.clientX - r.left) / r.width, (e.clientY - r.top) / r.height]); draw(); if (pts.length === 4) img.src = src(pts.flat()) })
    const range = h('input', {type: 'range', min: 0, max: Math.max(1, Math.floor(about?.duration || 60)), step: 1, value: t, 'aria-label': 'Moment in the video', style: 'width:100%', onchange: e => { t = +e.target.value; load() }})
    show(say(note || 'Slide to a moment where the whole neck is clear, then mark its four corners.'), pic, range, todo,
      h('div', {class: 'foot'}, h('span', {}, h('button', {class: 'link', onclick: load}, 'Start again'), ' ', more, ' ', h('button', {class: 'link', onclick: () => ask()}, 'Another video')), go))
    load()
  }

  function done(s) {
    const pc = x => Math.round(x * 100) + '%'
    const on = song().video_on
    const L = s.used_left ?? s.used, R = s.used_right
    const hand = (name, ok, yes, no, why) => h('div', {class: 'saw' + (ok ? ' ok' : '')}, h('b', {}, name), h('p', {}, ok ? yes : no), h('small', {}, why))
    show(hand('Fretting hand', L, on ? 'Clear. The tab now follows where this hand plays.' : 'Clear, but you chose to ignore this video.', 'Not clear enough to trust, so the tab was left alone.',
        `It could reach ${pc(s.agree)} of the notes heard, against ${pc(s.chance)} anywhere else on the neck.`),
      s.used_right === undefined ? null : hand('Strumming hand', R, on ? 'Clear. Strum arrows now follow the video.' : 'Clear, but you chose to ignore this video.', 'Not clear enough to trust, so the strum arrows come from the sound.',
        s.land ? `${pc(s.land)} of its strokes landed on notes, against ${pc(s.land_chance)} by luck.` : 'Too few clear strokes were seen.'),
      say(`The neck was visible in ${pc(s.neck_seen / Math.max(1, s.frames))} of the frames, and ${pc(s.matched)} of the video lined up with the song.`),
      h('div', {class: 'foot'}, h('span', {}, h('button', {class: 'link', onclick: () => ask()}, 'Use another video'), ' ', h('button', {class: 'link', onclick: () => mark(s.about)}, 'Mark the neck myself')),
        L || R ? h('button', {class: 'btn', onclick: () => fix({kind: 'video', on: !on})}, on ? 'Ignore the video' : 'Use the video') : null))
  }

  // Keeps checking after the panel is closed, so the new tab appears when the video has been watched.
  async function poll() {
    if (!alive() || mine !== round) return
    let s
    try { s = await api(path) } catch (x) { show(say(x.message)); return setTimeout(poll, 4000) }
    if (s.state === 'working') {
      show(h('p', {}, s.label + (s.progress ? `, ${Math.round(s.progress * 100)}%` : '')), h('div', {class: 'bar'}, h('i', {style: `transform:scaleX(${s.progress || 0})`})), say('You can close this and keep playing.'))
      return setTimeout(poll, 2500)
    }
    if (s.state === 'mark') {
      if (!open()) toast('The video is ready. Open More, then Watch the hands in a video, to mark the neck.')
      return mark(s.about, s.note)
    }
    if (s.state === 'done') {
      const v = song().video
      if (!v || v.agree !== s.agree || v.about?.youtube !== s.about?.youtube) { await reload(); if (!open()) toast(s.used_left || s.used_right || s.used ? 'The video has been watched. The tab now follows it.' : 'The video has been watched. It was not clear enough to change the tab.') }
      return done(s)
    }
    ask(s.state === 'failed' ? s.error : null)
  }
  poll()
}
