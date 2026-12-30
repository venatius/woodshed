// The pages in a real browser: node tests/page.mjs [address]     needs Edge or Chrome, and the app or the built demo running
// Fails on any script error, on a page wider than its screen, and on the bugs found so far.
import {spawn} from 'node:child_process'; import fs from 'node:fs'; import os from 'node:os'; import path from 'node:path'
const home = process.argv[2] || 'http://localhost:4777/', port = 9800 + Math.floor(Math.random() * 100), dir = fs.mkdtempSync(path.join(os.tmpdir(), 'woodshed-page-'))
const exe = ['C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe', 'C:/Program Files/Google/Chrome/Application/chrome.exe'].find(f => fs.existsSync(f))
const browser = spawn(exe, ['--headless=new', `--remote-debugging-port=${port}`, `--user-data-dir=${dir}`, '--no-first-run', '--mute-audio', '--autoplay-policy=no-user-gesture-required', 'about:blank'], {stdio: 'ignore'})
const sleep = ms => new Promise(r => setTimeout(r, ms)), errors = [], waiting = new Map(); let tab, n = 0, bad = 0
for (let i = 0; i < 60 && !tab; i++) { await sleep(200); try { tab = (await (await fetch(`http://127.0.0.1:${port}/json`)).json()).find(t => t.type === 'page') } catch {} }
const ws = new WebSocket(tab.webSocketDebuggerUrl); await new Promise(r => ws.onopen = r)
ws.onmessage = m => { const d = JSON.parse(m.data); if (d.id) { waiting.get(d.id)(d); waiting.delete(d.id) } else if (d.method === 'Runtime.exceptionThrown') errors.push(d.params.exceptionDetails.exception?.description || d.params.exceptionDetails.text) }
const call = (method, params = {}) => new Promise(r => { waiting.set(++n, r); ws.send(JSON.stringify({id: n, method, params})) })
const js = async code => { const r = (await call('Runtime.evaluate', {expression: `(async()=>{${code}})()`, awaitPromise: true, returnByValue: true, userGesture: true})).result; if (r.exceptionDetails) errors.push(r.exceptionDetails.exception?.description); return r.result?.value }
const until = async (code, ms = 15000) => { for (const end = Date.now() + ms; Date.now() < end; await sleep(100)) if (await js(`return !!(${code})`)) return true; return false }
const size = (width, height, mobile = false) => call('Emulation.setDeviceMetricsOverride', {width, height, deviceScaleFactor: 1, mobile})
const ok = (what, yes, more = '') => { console.log(yes ? 'ok  ' : 'FAIL', what, more); if (!yes) bad++ }
const wide = 'return document.documentElement.scrollWidth <= innerWidth'
const inView = `const c = document.querySelector('.sys .cur.on')?.getBoundingClientRect(), s = document.querySelector('.score').getBoundingClientRect(); return !!c && c.top >= s.top - 2 && c.bottom <= s.bottom + 2`
try {
  await call('Page.enable'); await call('Runtime.enable'); await size(1440, 900); await call('Page.navigate', {url: home})
  ok('first screen shows real tab', await until(`document.querySelector('.taste .n')`))
  await js(`document.querySelector('.hear').click()`); ok('Play this makes sound and moves', await until(`document.querySelector('.hear').innerText.includes('Pause') && document.querySelector('.taste .n.on')`))
  await size(390, 844, true); await sleep(300); ok('home fits a phone', await js(wide))
  await size(1440, 900); await js(`document.querySelector('.taste a').click()`)
  ok('player opens', await until(`document.querySelector('.score .n')`)); let t = Date.now(); ok('sound is ready', await until(`window.__ws?.p.ready`), `${Date.now() - t} ms after the tab`)
  // Starting a loop from a later line used to scroll the line being played out of view.
  await js(`const s = __ws.song.sections[0], b = __ws.song.bars; __ws.p.setLoop(null); __ws.p.pos = 0; document.querySelector('.score').focus()`)
  const last = await js(`const s = __ws.song.sections.find(s => s.last - s.first > 6) || __ws.song.sections[0]; __ws.p.seek(__ws.song.bars[s.last].start + .1); dispatchEvent(new KeyboardEvent('keydown', {key: 'ArrowLeft', bubbles: true})); return s.last`)
  await sleep(300); await js(`document.querySelector('.pp').click()`); await until('__ws.p.playing'); await sleep(200)
  await js(`[...document.querySelectorAll('.tog')].find(b => b.title.startsWith('Loop')).click()`); await sleep(900); ok('a loop keeps the played line in view', await js(inView), `from bar ${last}`)
  // A phone held sideways has no room for the neck. Drawing it at no size used to stop everything.
  await size(844, 390, true); await sleep(500); const a = await js('return __ws.p.time'); await sleep(1200)
  ok('sideways phone keeps moving', await js(`return document.querySelector('.sys .cur.on') && __ws.p.time !== ${a}`)); ok('sideways phone has Back and Loop', await js(`return ['.who a', '.dock .tog', '.tl'].every(q => document.querySelector(q)?.getBoundingClientRect().width > 20)`)); ok('sideways page fits', await js(wide))
  await size(390, 844, true); await sleep(500); ok('player fits a phone', await js(wide))
  await size(1440, 900); await sleep(300); for (const k of ['2', '3', 'e', '1', 'e']) { await js(`document.body.dispatchEvent(new KeyboardEvent('keydown', {key: '${k}', bubbles: true}))`); await sleep(250) }
  // A repeated strum is one line. Clicking it writes the bar out, and Shorten folds it again. Not every recording has one.
  const fold = await js(`const b = document.querySelector('.beat'); if (!b) return null; const k = b.dataset.fold, count = () => document.querySelectorAll('.score .n').length, hit = q => document.querySelector(q)?.dispatchEvent(new MouseEvent('click', {bubbles: true})), wait = () => new Promise(r => setTimeout(r, 300)); const before = count(); hit('.beat'); await wait(); const opened = count(); hit('.fold[data-fold="' + k + '"]'); await wait(); return [before, opened, count()]`)
  if (fold) ok('a repeated strum opens and folds', fold[1] > fold[0] && fold[2] === fold[0], fold.join(' > '))
  if (await js('return !window.WOODSHED_DEMO')) {
    // One piece of sound that never arrives must say so, and Play must fetch it again.
    await js(`const real = window.fetch; window.fetch = (u, ...a) => window.__cut && String(u).includes('/piece') && +new URL(u, location).searchParams.get('at') >= 36 ? Promise.resolve(new Response('', {status: 500})) : real(u, ...a); window.__cut = true; const h = location.hash; location.hash = '#/'; await new Promise(r => setTimeout(r, 900)); location.hash = h`)
    await until(`window.__ws?.p.ready && __ws.p.next === 3`); await js(`__ws.p.pause(); __ws.p.seek(60); document.querySelector('.pp').click()`)
    ok('missing sound is reported', await until(`document.querySelector('#toast.on')?.innerText.includes('did not load') && !__ws.p.playing && !__ws.p.starting`))
    await js(`window.__cut = false; document.querySelector('.pp').click()`); ok('and plays once it is back', await until(`__ws.p.playing && __ws.p.time > 60.2`))
    await js(`document.querySelector('.pp').click()`)
  }
  ok('every view opens', await js(`return !!document.querySelector('.score .n')`)); ok('no script errors', !errors.length, errors.join('\n'))
} finally { await call('Browser.close').catch(() => {}); await sleep(300); browser.kill(); try { fs.rmSync(dir, {recursive: true, force: true}) } catch {} process.exit(bad ? 1 : 0) }
