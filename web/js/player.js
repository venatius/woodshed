// One stretching engine plays every instrument on a single clock, so they can never drift apart.
import SignalsmithStretch from '../vendor/SignalsmithStretch.mjs'
import {piece, whole, PIECE} from './sound.js'

// Channels: guitar L/R, vocals, bass, drums, rest L/R
const LAYOUT = {guitar: [0, 1], vocals: [2], bass: [3], drums: [4], rest: [5, 6]}

// Tells the server a song is playing, so work on other songs steps back. It forgets after 12 seconds.
const tell = () => window.WOODSHED_DEMO || fetch('/api/playing', {method: 'POST'}).catch(() => {})

export class Player {
  constructor() {
    this.rate = 1; this.playing = false; this.pos = 0; this.loop = null; this.vol = {guitar: 1, vocals: 1, bass: 1, drums: 1, rest: 1}; this.onloop = null
    this.duration = 0; this.total = 0; this.buffered = 0; this.ready = false
  }
  async load(id, progress) {
    this.ctx = new AudioContext({sampleRate: 48000, latencyHint: 'playback'})
    // The unused input matters: with none, the library crashes the first time it is paused.
    this.node = await SignalsmithStretch(this.ctx, {numberOfInputs: 1, numberOfOutputs: 1, outputChannelCount: [7]})
    const split = this.ctx.createChannelSplitter(7), merge = this.ctx.createChannelMerger(2)
    this.master = this.ctx.createDynamicsCompressor()
    this.master.threshold.value = -3; this.master.ratio.value = 12; this.master.knee.value = 3
    this.node.connect(split)
    this.gain = {}
    for (const [stem, idx] of Object.entries(LAYOUT)) {
      const g = this.gain[stem] = idx.map(() => this.ctx.createGain())
      idx.forEach((c, k) => {
        split.connect(g[k], c)
        if (idx.length === 2) g[k].connect(merge, 0, k)
        else { g[k].connect(merge, 0, 0); g[k].connect(merge, 0, 1) }
      })
      this.volume(stem, this.vol[stem] ?? 1)
    }
    merge.connect(this.master); this.master.connect(this.ctx.destination)
    if (window.WOODSHED_DEMO) {
      const b = await whole(id, this.ctx), g = b.getChannelData(0), none = new Float32Array(g.length)
      this.duration = this.total = b.duration
      await this.node.addBuffers([g, g, none, none, none, none, none]); this.buffered = b.duration; this.ready = true; return
    }
    // Pieces go in one after another. Play works as soon as the place to start from is in, and the rest follows.
    return new Promise((ok, no) => {
      // A piece that never arrives stops the filling there. Playing into the gap asks for it again.
      this.refill = () => { this.refill = null; this.fill(id, q => { progress?.(q); if (!this.far()) { this.ready = true; ok() } }).catch(x => { this.refill = again; no(x); if (this.starting) this.lost() }) }
      const again = this.refill; again()
    })
  }
  async fill(id, step) {
    const wait = ms => new Promise(r => setTimeout(r, ms))
    const get = async k => { for (const ms of [700, 2500, 0]) try { return await piece(id, k * PIECE, PIECE) } catch (x) { if (!ms || this.shut) throw x; await wait(ms) } }
    const from = this.next || 0, ahead = []; ahead[from] = get(from)
    ahead[from].catch(() => {})
    for (let k = from; ; k++) {
      this.next = k
      const {chans, total} = await ahead[k]; ahead[k] = null
      if (this.shut) return
      this.duration = this.total = total
      const last = Math.ceil(total / PIECE) - 1
      for (let j = k + 1; j <= Math.min(last, k + 3); j++) if (ahead.length <= j) { ahead.push(get(j)); ahead[j].catch(() => {}) }
      this.buffered = await this.node.addBuffers(chans)
      if (k >= last) this.buffered = total
      step(this.buffered / total); this.reached?.()
      if (k >= last) return
    }
  }
  /** Is the place to play from still on its way? */
  far() { return this.buffered < Math.min(this.total || 1e9, this.pos + 3) }
  // Play on from here as soon as the sound for it has arrived.
  hold(clicks) {
    this.hush(); this.node.stop(this.ctx.currentTime); this.playing = false; this.starting = true
    this.reached = () => { if (this.far()) return; this.reached = null; if (this.starting) { this.starting = false; this.play(clicks) } }
    this.refill?.()
  }
  // The sound for this spot could not be fetched, even after trying again.
  lost() { this.pause(); this.onlost?.() }
  volume(stem, v) {
    this.vol[stem] = v
    this.gain?.[stem]?.forEach(g => g.gain.setTargetAtTime(v * v, this.ctx.currentTime, 0.015))
  }
  get lag() { return (this.ctx?.outputLatency || this.ctx?.baseLatency || 0) }
  // Worked out from what was scheduled. The engine's own inputTime runs about 0.12 s ahead of the sound.
  get time() {
    if (!this.playing) return this.pos
    const t = this.pos + Math.max(0, this.ctx.currentTime - this.startAt - this.lag) * this.rate, l = this.active
    if (l && t >= l[1]) {
      const n = Math.floor((t - l[0]) / (l[1] - l[0]))
      if (n > this.passes) { this.passes = n; queueMicrotask(() => this.onloop?.()) }
      return l[0] + (t - l[0]) % (l[1] - l[0])
    }
    if (!l && t >= this.duration - 0.02) { queueMicrotask(() => { if (this.playing) { this.pause(); this.pos = 0; this.onend?.() } }); return this.duration }
    return t
  }
  plan(at, input) {
    const l = this.active = this.loop && input < this.loop[1] ? this.loop : null
    this.passes = 0
    this.node.schedule({output: at, active: true, input, rate: this.rate, loopStart: l ? l[0] : 0, loopEnd: l ? l[1] : 0})
  }
  async play(clicks) {
    if (this.playing || this.starting) return
    this.starting = true
    await this.ctx.resume()
    if (!this.starting) return                       // paused before it began
    if (this.far()) return this.hold(clicks)
    this.starting = false
    let at = this.ctx.currentTime + 0.12
    if (clicks) {
      for (let i = 0; i < clicks.n; i++) this.click(at + i * clicks.gap / this.rate, i === 0)
      at += clicks.n * clicks.gap / this.rate
    }
    this.startAt = at; this.playing = true
    tell(); clearInterval(this.telling); this.telling = setInterval(tell, 4000)
    this.plan(at, this.pos)
  }
  pause() {
    clearInterval(this.telling)
    this.starting = false; this.reached = null
    if (!this.playing) return
    const t = this.time; this.playing = false; this.pos = t
    this.node.stop(this.ctx.currentTime)
    this.hush()
  }
  hush() { this.clicks?.forEach(o => { try { o.stop() } catch {} }); this.clicks = [] }
  seek(t) {
    this.pos = Math.max(0, Math.min(this.duration - 0.05, t))
    if (this.playing) this.jump()
  }
  jump() {
    if (this.far()) return this.hold()
    this.hush()                                      // moving during the count-in starts the music at once
    this.startAt = this.ctx.currentTime + 0.06
    this.plan(this.startAt, this.pos)
  }
  setRate(r) { const t = this.time; this.rate = r; if (this.playing) { this.pos = t; this.jump() } }
  setLoop(l) { const t = this.time; this.loop = l; if (this.playing) { this.pos = l && (t < l[0] || t > l[1]) ? l[0] : t; this.jump() } else if (l) this.pos = l[0] }
  click(at, strong) {
    const o = this.ctx.createOscillator(), g = this.ctx.createGain()
    o.frequency.value = strong ? 1500 : 1000
    g.gain.setValueAtTime(0.0001, at); g.gain.exponentialRampToValueAtTime(0.35, at + 0.002); g.gain.exponentialRampToValueAtTime(0.0001, at + 0.06)
    o.connect(g).connect(this.ctx.destination); o.start(at); o.stop(at + 0.08);
    (this.clicks ??= []).push(o)
  }
  close() { this.shut = true; this.pause(); this.ctx?.close() }
}
