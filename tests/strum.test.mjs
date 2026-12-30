// node --test tests/strum.test.mjs
import test from 'node:test'; import assert from 'node:assert/strict'
import {shorten} from '../web/js/strum.js'
const E = [0, 2, 2, 1, 0, 0], one = () => 'E'
const strum = (slot, frets = E, conf = .8) => frets.flatMap((fret, string) => fret == null ? [] : [{slot, string, fret, conf, t: slot / 8, d: .1, key: slot + ':' + string}])
const at = (r, slot) => r.notes.filter(n => n.slot === slot).map(n => n.string + ':' + n.fret).sort()

test('a repeated strum is written once', () => {
  const r = shorten([0, 2, 4, 6].flatMap(s => strum(s)), one)
  assert.equal(r.notes.length, 6); assert.deepEqual(r.marks.map(m => m.slot), [2, 4, 6])
})
test('a clear extra note stays, a doubtful one goes', () => {
  const v = [0, 2, 4, 6].flatMap(s => strum(s)); v.find(n => n.key === '4:5').fret = 3
  assert.deepEqual(at(shorten(v, one), 4), ['5:3'])
  v.find(n => n.key === '4:5').conf = .3; assert.deepEqual(at(shorten(v, one), 4), [])
})
test('a different shape is written out in full', () => {
  const r = shorten([...[0, 2, 4].flatMap(s => strum(s)), ...strum(6, [null, 3, 5, 5, 5, 3])], one)
  assert.equal(at(r, 6).length, 5); assert.ok(!r.marks.some(m => m.slot === 6))
})
test('each chord gets its own grip', () => {
  const r = shorten([...[0, 1, 2].flatMap(s => strum(s)), ...[4, 5, 6].flatMap(s => strum(s, [3, 2, 0, 0, 0, 3]))], t => t < .5 ? 'E' : 'G')
  assert.equal(at(r, 0).length, 6); assert.equal(at(r, 4).length, 6); assert.equal(r.marks.length, 4)
})
test('fixes and techniques are never hidden', () => {
  const v = [0, 2, 4, 6].flatMap(s => strum(s)); v.find(n => n.key === '4:1').fixed = true; v.find(n => n.key === '6:2').tech = 'slide'
  const r = shorten(v, one); assert.deepEqual(at(r, 4), ['1:2']); assert.deepEqual(at(r, 6), ['2:2'])
})
test('picking and short bursts are left alone', () => {
  const v = [...strum(0), ...strum(2), {slot: 4, string: 5, fret: 7, conf: .9, t: .5, d: .1}]
  const r = shorten(v, one); assert.equal(r.notes.length, v.length); assert.equal(r.marks.length, 0)
})
test('the first strum shows a string it only caught later', () => {
  const v = [strum(0, [0, 2, 2, 1, null, null]), strum(2), strum(4), strum(6)].flat()
  assert.equal(at(shorten(v, one), 0).length, 6)
})
