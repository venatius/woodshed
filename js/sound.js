// Getting the recording out of storage. The app sends short pieces, already unpacked, so sound starts at once.
// The online demo has plain files, and nothing but guitar in them.
const DEMO = !!window.WOODSHED_DEMO
export const PIECE = 12                                // seconds

// Seven channels from the app: guitar left and right, singing, bass, drums, the rest left and right.
export async function piece(id, from, seconds, only = '') {
  const r = await fetch(`/audio/${id}/piece?at=${from}&seconds=${seconds}${only && '&only=' + only}`)
  if (!r.ok) throw new Error('The audio for this song is missing.')
  const raw = new Int16Array(await r.arrayBuffer()), n = +r.headers.get('X-Channels'), len = raw.length / n
  const chans = Array.from({length: n}, (_, c) => { const o = new Float32Array(len); for (let i = 0, k = c * len; i < len; i++, k++) o[i] = raw[k] / 16384; return o })
  return {chans, total: +r.headers.get('X-Seconds')}
}
const kept = new Map()
export function whole(id, ctx) {
  if (!kept.has(id)) kept.set(id, (async () => {
    // The small file plays almost everywhere. Older Safari cannot read it and gets the large one.
    for (const kind of ['ogg', 'flac']) {
      try { const r = await fetch(`audio/${id}/guitar.${kind}`); if (r.ok) return await ctx.decodeAudioData(await r.arrayBuffer()) } catch {}
    }
    kept.delete(id); throw new Error('The recording could not be loaded. Check your internet connection and try again.')
  })())
  return kept.get(id)
}
/** A few seconds of the guitar, for the home page. */
export async function clip(id, from, to, ctx) {
  if (!DEMO) { const {chans} = await piece(id, from, to - from, 'guitar'); return chans }
  const b = await whole(id, ctx), d = b.getChannelData(0).slice(Math.round(from * b.sampleRate), Math.round(to * b.sampleRate))
  return [d, d]
}
