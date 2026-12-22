import assert from 'node:assert/strict'
import test from 'node:test'
import { frameAt, indexTrajectory, TRAJECTORY_LIMIT } from '../src/trajectoryFrames.ts'

const frame = (comment, z='0') => '2\n'+comment+'\nH 0 0 '+z+'\nH 0.74 0 0\n'

test('ORCA trajectory preserves each XYZ block and the energy from its own comment', () => {
  const first = frame('Coordinates from ORCA-job job E -154.833363354050','0.123456789012345')
  const second = frame('','1.23D-2')
  const third = frame('Step 3, Energy = -1.54835D+02 Eh')
  const data = indexTrajectory('\uFEFF\n'+first.replaceAll('\n','\r\n')+'\n '+second+third.trimEnd())
  assert.equal(data.starts.length,3)
  assert.equal(frameAt(data,0).xyz,first)
  assert.equal(frameAt(data,0).energy,'-154.833363354050')
  assert.equal(frameAt(data,1).energy,null)
  assert.equal(frameAt(data,1).atoms[0].z,.0123)
  assert.equal(frameAt(data,2).xyz,third)
  assert.equal(frameAt(data,2).energy,'-1.54835E+02')
  assert.throws(() => frameAt(data,3), RangeError)
})

test('cycle numbers, non-Hartree units and malformed energies are not treated as Eh', () => {
  for (const comment of ['Cycle 33', 'E = -1.2 eV','Energy = -1.23e999', 'Coordinates from ORCA-job job3']) {
    assert.equal(frameAt(indexTrajectory(frame(comment)),0).energy,null)
  }
})

test('rejects truncated or inconsistent frames without losing the original coordinate precision', () => {
  for (const text of ['', '0\n\n', 'foo\n', frame('')+'1\n\nHe 0 0 0', frame('')+'2\n\nH 0 0 0\n']) {
    assert.throws(() => indexTrajectory(text))
  }
  const malformed = indexTrajectory(frame('good')+frame('bad','NaN'))
  assert.equal(frameAt(malformed,0).atoms.length,2)
  assert.deepEqual(frameAt(malformed,1).atoms,[])
  assert.throws(() => indexTrajectory(' '.repeat(TRAJECTORY_LIMIT+1)), /20 MB/)
})
