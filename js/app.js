import {library, progressPage} from './library.js'

export const app = document.getElementById('app')
export const h = (tag, attrs = {}, ...kids) => {
  const e = document.createElement(tag)
  for (const [k, v] of Object.entries(attrs)) {
    if (k.startsWith('on')) e.addEventListener(k.slice(2), v)
    else if (k === 'class') e.className = v
    else if (v === true) e.setAttribute(k, '')
    else if (v !== false && v != null) e.setAttribute(k, v)
  }
  for (const c of kids.flat()) if (c != null && c !== false) e.append(c)
  return e
}
export const DEMO = !!window.WOODSHED_DEMO            // set only in the online demo, which has no server
export async function api(path, method = 'GET', body) {
  if (DEMO) return (await import('./demo.js')).api(path, method, body)
  let r
  try {
    r = await fetch('/api' + path, {method, headers: body && !(body instanceof FormData) ? {'Content-Type': 'application/json'} : {}, body: body instanceof FormData ? body : body && JSON.stringify(body)})
  } catch { throw new Error('Woodshed is not running. Start it again, then reload this page.') }
  const j = await r.json().catch(() => ({}))
  if (!r.ok) throw new Error(typeof j.detail === 'string' ? j.detail : 'Something went wrong. Try again.')
  return j
}
let tt
export function toast(msg, stay) {
  const t = document.getElementById('toast'); t.textContent = msg; t.classList.add('on')
  clearTimeout(tt); if (!stay) tt = setTimeout(() => t.classList.remove('on'), 3500)
}
export const store = {
  get(k, d) { try { return JSON.parse(localStorage.getItem('ws.' + k)) ?? d } catch { return d } },
  set(k, v) { try { localStorage.setItem('ws.' + k, JSON.stringify(v)) } catch {} },
}
// Windows can have animations switched off, which would hide all of Woodshed's. So the app keeps its own switch.
export const still = {get matches() { return document.documentElement.dataset.motion === 'off' }}
export const motion = on => { document.documentElement.dataset.motion = on ? 'on' : 'off'; store.set('motion', on) }
export function theme(next) {
  const t = next ?? store.get('theme', 'dark')
  document.documentElement.dataset.theme = t; if (next) store.set('theme', next)
  return t
}
const pop = document.getElementById('pop')
let popBack
export function popover(anchor, content, wide) {
  if (!pop.contains(document.activeElement)) popBack = document.activeElement
  pop.inert = false; pop.setAttribute('aria-label', content.find(x => x?.tagName === 'H3')?.textContent || 'Options')
  pop.className = 'pop' + (wide ? ' wide' : ''); pop.replaceChildren(...content.filter(Boolean)); pop.hidden = false
  const a = anchor.getBoundingClientRect(), p = pop.getBoundingClientRect()
  pop.style.left = Math.max(12, Math.min(innerWidth - p.width - 12, a.left)) + 'px'
  let y = a.bottom + 8
  if (y + p.height > innerHeight - 12) y = Math.max(12, a.top - p.height - 8)
  pop.style.top = y + 'px'
  pop.querySelector('input,select,textarea,button')?.focus({preventScroll: true})
}
export function closePop() { if (pop.hidden) return false; pop.hidden = true; popBack?.isConnected && popBack.focus?.({preventScroll: true}); return true }
addEventListener('pointerdown', e => { if (!pop.hidden && !pop.contains(e.target)) closePop() }, true)
addEventListener('keydown', e => { if (e.key === 'Escape' && closePop()) e.stopImmediatePropagation() }, true)

let leave, turn = 0
// Swap pages with a short cross-fade, and let the song's picture travel from the list to the player.
export function swap(node) {
  const go = () => app.replaceChildren(node)
  if (!document.startViewTransition || document.visibilityState !== 'visible' || !app.firstChild || still.matches) return go()
  try { const v = document.startViewTransition(go); v.finished.catch(() => {}); v.ready.catch(() => {}); return v.updateCallbackDone.catch(() => {}) } catch { go() }
}
async function route() {
  leave?.(); leave = null; closePop()
  const mine = ++turn; let done
  const [, page, id] = location.hash.split('/')
  if (page === 'song' && id) done = await (await import('./song.js')).openSong(decodeURIComponent(id), () => mine === turn)
  else if (page === 'progress') done = await progressPage(() => mine === turn)
  else done = await library()
  if (page !== 'song') (window.requestIdleCallback || setTimeout)(() => import('./song.js').catch(() => {}))     // ready for the first click
  if (mine === turn) leave = done; else done?.()       // the user moved on while this page was opening
}
// The local app is on by default; the public demo follows the visitor's own setting.
theme(); motion(store.get('motion', !(window.WOODSHED_DEMO && matchMedia('(prefers-reduced-motion:reduce)').matches)))
addEventListener('hashchange', route)
route()
