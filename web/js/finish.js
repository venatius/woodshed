// Every song wears a guitar finish. It colours only what is being played.
import {store} from './app.js'
export const FINISHES = [
  ['Fiesta red', '#f0694f', '#b8321a'], ['Surf green', '#8fd0b6', '#23694e'], ['Butterscotch', '#ecb65f', '#8a5608'], ['Daphne blue', '#8fc0e0', '#28638a'],
  ['Shell pink', '#efaea2', '#a04a3a'], ['Graffiti yellow', '#e8d468', '#6d5c00'], ['Lake placid', '#63aee0', '#1b6494'], ['Tangerine', '#f39250', '#a5480c'],
]
const hash = s => [...s].reduce((a, c) => (a * 31 + c.charCodeAt(0)) >>> 0, 7)
export const finishOf = id => { const k = store.get('finish', {})[id]; return FINISHES[k ?? hash(id) % FINISHES.length] }
export const setFinish = (id, k) => { store.set('finish', {...store.get('finish', {}), [id]: k}); wear(id) }
export function wear(id) {
  const [, dark, light] = finishOf(id), r = document.documentElement.style
  r.setProperty('--finish-dark', dark); r.setProperty('--finish-light', light)
}
