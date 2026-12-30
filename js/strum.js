// Steady strumming repeats one grip many times. Written out it is a wall of numbers, so the grip is written once and
// every later strum becomes a single line. What the hand really does differently stays: another chord, a clear extra note.
export const UNSURE = 0.5, FAIR = 0.6         // below the first a note is right about half the time, below the second about two times in three
const KEEP = n => n.fixed || n.tech           // the player's own fixes and anything with a technique are always written

/** One bar's notes (one per string and slot). chordOf(t) names the chord at a moment.
 *  Returns {notes, marks}: what to write, and the strums drawn as lines ({slot, t, off, lo, hi}). */
export function shorten(vis, chordOf) {
  const slots = new Map(), runs = new Map(), hide = new Set(), extra = [], marks = []
  for (const n of vis) slots.has(n.slot) ? slots.get(n.slot).push(n) : slots.set(n.slot, [n])
  for (const g of [...slots.values()].filter(g => g.length > 2).sort((a, b) => a[0].slot - b[0].slot)) {
    const c = chordOf(Math.min(...g.map(n => n.t))); runs.has(c) ? runs.get(c).push(g) : runs.set(c, [g])
  }
  for (const all of runs.values()) {
    if (all.length < 3) continue
    const grip = new Map()                    // string -> the clearest note at the fret most of these strums use
    for (let s = 0; s < 6; s++) {
      const by = new Map()
      for (const g of all) for (const n of g) if (n.string === s) by.set(n.fret, [...(by.get(n.fret) || []), n])
      const top = [...by.values()].sort((a, b) => b.length - a.length)[0]
      if (top && top.length >= Math.max(2, all.length / 3)) grip.set(s, top.reduce((a, b) => b.conf > a.conf ? b : a))
    }
    const same = n => grip.get(n.string)?.fret === n.fret
    const run = all.filter(g => g.filter(same).length * 2 >= g.length)
    if (grip.size < 3 || run.length < 3) continue
    run.forEach((g, i) => {
      for (const n of g) if (!KEEP(n) && (same(n) ? i : n.conf < FAIR)) hide.add(n)
      const t = Math.min(...g.map(n => n.t)), off = Math.max(...g.map(n => n.off ?? n.t + n.d))
      if (i) return marks.push({slot: g[0].slot, t, off, lo: Math.min(...g.map(n => n.string)), hi: Math.max(...g.map(n => n.string))})
      // The first strum shows the whole grip, even a string it only caught later on.
      for (const [s, n] of grip) if (!g.some(m => m.string === s && !hide.has(m))) extra.push({...n, slot: g[0].slot, t, off, key: undefined, tech: undefined, grip: true})
    })
  }
  return {notes: [...vis.filter(n => !hide.has(n)), ...extra].sort((a, b) => a.t - b.t), marks}
}
