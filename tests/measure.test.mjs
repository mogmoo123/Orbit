import test from 'node:test'
import assert from 'node:assert/strict'
import {distance, panZoom, pickAtom, scaleBar} from '../src/measure.ts'

test('distance uses unprojected XYZ coordinates and updates between frames', () => {
  const a = {x:2, y:3, z:-2}
  const b = {x:2.3, y:3.4, z:-.8}
  assert.ok(Math.abs(distance(a,b)-1.3)<1e-12)
  assert.equal(distance(a,b),distance(b,a))
  assert.equal(distance(a,{...a,z:2}),4)
  assert.equal(distance(a,a),0)
})

test('atom picking respects surface depth, touch tolerance and misses', () => {
  const projected = [
    {x:100,y:80,z:1,r:20},
    {x:103,y:80,z:3,r:8},
    {x:125,y:80,z:30,r:9},
  ]
  assert.equal(pickAtom(projected,103,80,8),0)
  assert.equal(pickAtom(projected,117,80,8),2)
  assert.equal(pickAtom(projected,141,80,8),2)
  assert.equal(pickAtom(projected,141,80,3),-1)
  assert.equal(pickAtom([],100,80,20),-1)
})

test('scale bar tracks zoom and width without rounding the screen length', () => {
  for (const pixels of [.4,1,3,5.2,51,81.123,400,1100]) {
    const bar=scaleBar(pixels,55)
    assert.ok(bar.width <= 55.00001 && bar.width > 20)
    assert.ok(Math.abs(bar.angstrom * pixels - bar.width)<1e-9)
  }
  assert.equal(scaleBar(0,60),null)
  assert.equal(scaleBar(1,0),null)
})

test('pinching keeps the same point under the moving midpoint even at zoom limits', () => {
  const view = {x:.02, y:-.04, zoom:1.5}
  for (const factor of [.001,.7,1,1.4,100]) {
    const end = panZoom(view,.01,.03,factor,.12,.2)
    assert.ok(end.zoom>=.15 && end.zoom<=24)
    assert.ok(Math.abs((.12-view.x)/view.zoom-(.13-end.x)/end.zoom)<1e-12)
    assert.ok(Math.abs((.2-view.y)/view.zoom-(.23-end.y)/end.zoom)<1e-12)
  }
})
