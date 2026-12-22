import test from 'node:test'
import assert from 'node:assert/strict'
import { getResources, parseAtoms, replaceCoords, toXYZ } from '../src/chem.ts'

const xyz = '2\nE = -100.342\ncl 0 0.1234567890123 -1.623E-1\nH +1. .2 2d+1\n'
const geometry = [
  { symbol: 'Cl', x: 0, y: 0.1234567890123, z: -0.1623 },
  { symbol: 'H', x: 1, y: 0.2, z: 20 },
]

test('ORCA, bare coordinates, and XYZ round-trip with blank and populated comments', () => {
  const rows = xyz.split('\n').slice(2).join('\n')
  for (const text of [rows, xyz, '! SP\n*XYZ -1 2\n' + rows + '*\n%scf MaxIter 100 end']) {
    assert.deepEqual(parseAtoms(text), geometry)
  }
  assert.deepEqual(parseAtoms(toXYZ(geometry)), geometry)
  assert.deepEqual(parseAtoms(toXYZ(geometry, 'HCl\nenergy')), geometry)
})

test('partial or malformed XYZ never silently drops atoms', () => {
  for (const text of [
    '2\ncomment\nC 1 1 1',
    '2\ncomment\n# missing\nC 1 1 1',
    'H 0 0 0\nH 1 0',
    'H NaN 0 0',
    'W 0 1e999 234',
    'Qx 0 1 2',
    '* xyz 0 1\nH 0 0 1',
    xyz + xyz,
  ]) {
    assert.deepEqual(parseAtoms(text), [])
    assert.throws(() => replaceCoords('', text))
  }
})

test('coordinate replacement preserves charge, multiplicity, comments, line endings and trailing blocks', () => {
  const before = '! B3LYP\r\n* xyz -1 2 # ion\r\n'
  const after = '*  # end\r\n%output PrintLevel Normal end\r\n'
  const result = replaceCoords(before + 'F 0 0 0\r\n' + after, xyz)
  assert.ok(result.startsWith(before) && result.endsWith(after))
  assert.equal(/(^|[^\r])\n/.test(result), false)
  assert.deepEqual(parseAtoms(result), geometry)
  assert.throws(() => replaceCoords('* xyz 0 1\nH 0 1 0', xyz))
  assert.throws(() => replaceCoords('* xyz 0 1\n*\n*xyz 0 1\n*', xyz))
})

test('XYZ import appends a block or inlines an external reference', () => {
  assert.match(replaceCoords('! SP', xyz), /^! SP\n\n\* xyz 0 1\nCl/)
  const result = replaceCoords('! SP\n*xyzfile -1 2 sample.xyz\n', xyz)
  assert.match(result, /\*xyz -1 2\nCl/)
  assert.deepEqual(parseAtoms(result), geometry)
})

test('resource hints ignore comments and recognize simple PAL and block forms', () => {
  assert.deepEqual(getResources('# ! PAL4\r\n# %maxcore 880\r\n! SP'), { cores: null, maxcore: null })
  assert.deepEqual(getResources('! SP PAL8 # PAL4\n%maxcore 1800'), { cores: 8, maxcore: 1800 })
  assert.deepEqual(getResources('%PAL\n# nprocs 10\n NProcs = 3\nend\n%MaxCore=800'), { cores: 3, maxcore: 800 })
  assert.deepEqual(getResources('! # PAL2 # PAL16'), { cores: 16, maxcore: null })
  assert.deepEqual(getResources('%pal nprocs_world 2 end'), { cores: 2, maxcore: null })
})

test('ORCA Bohrs preview, XYZ export, coordinate import and new block all convert exactly once', () => {
  const a0 = 0.529177210544
  const source = '! HF # Angs # BOHRS SP\n*xyz +1 2\nHe 1 0 -2\n*\n'
  const atoms = parseAtoms(source)
  assert.deepEqual(atoms, [{ symbol: 'He', x: a0, y: 0, z: -2*a0 }])
  assert.deepEqual(parseAtoms(toXYZ(atoms, '!Bohrs')), atoms)
  const modified = replaceCoords(source, '1\ninput in Å\nHe 0.529177210544 0 -1.058354421088')
  assert.match(modified, /\*xyz \+1 2\nHe\s+1\.0000000000\s+0\.0000000000\s+-2\.0000000000/)
  assert.deepEqual(parseAtoms(modified), atoms)
  assert.deepEqual(parseAtoms(replaceCoords('!Bohrs', toXYZ(atoms))), atoms)
  assert.deepEqual(parseAtoms('! Angs # Bohrs\n*xyz 0 1\nHe 1 0 0\n*')[0].x, 1)
  assert.deepEqual(parseAtoms('! Angs\n' + source), [])
  assert.throws(() => replaceCoords('! Angs\n' + source, xyz), /단위 중복/)
})

test('invalid headers and mixed blocks cannot silently replace a valid structure', () => {
  for (const header of ['*xyz 0 0', '*xyz 0 1.5', '*xyz 0 1 extra', '*xyz 0 1\n*xyz 1 2']) {
    const source = header + '\nHe 0 0 0\n*'
    assert.deepEqual(parseAtoms(source), [])
    assert.throws(() => replaceCoords(source, xyz))
  }
  for (const row of ['C(1) 0 0 0', 'H: 0 0 0', 'H 0 0 0 M = 2.0', 'Q 0.5 0 0 0']) {
    assert.throws(() => replaceCoords('*xyz 0 1\n' + row + '\n*', xyz), /특수 원자/)
  }
  assert.throws(() => toXYZ([{ symbol: 'H', x: NaN, y: 0, z: 0 }]))
  assert.throws(() => toXYZ([{ symbol: 'Fo', x: 0, y: 0, z: 0 }]))
})
