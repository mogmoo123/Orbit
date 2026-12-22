import test from 'node:test'
import assert from 'node:assert/strict'
import { diagnostics } from '../src/diagnostics.ts'

const hydrogen = '* xyz 0 2\nH 0 0 0\n*'
const errors = input => diagnostics(input).filter(issue => issue.level === 'error')

test('standard inputs, comments and supported resource declarations', () => {
  const water = '* XYZ 0 1\nO 0 0 0\nH .75 0 +.50\nH -0.75d0 0 5e-1\n*'
  for (const prefix of [
    '! B3LYP Opt # PAL4 # PAL2',
    '! SP PAL4(2x2)\n# %maxcore 800\n%maxcore 1600',
    '%pal nprocs_world 4 nprocs_group 2 end',
    '%PAL\n NProcs = 4\nend\n%MaxCore 1024',
    '%geom\n Constraints\n { B 0 1 C }\n end\nend',
    '%scf\n SOSCF\n Start 0.002\n end\nend',
  ]) assert.deepEqual(diagnostics(prefix + '\n' + water), [])
})

test('XYZ headers and rows report one-based editor lines, excluding comments', () => {
  const input = '! HF\r\n# note\r\n* xyz +1 0\r\nC 1 2\r\nFo 0 0 1\r\nO - 0 1\r\nH 1 2 1e999\r\n*'
  assert.deepEqual(errors(input).map(d => d.line), [3, 4, 5, 6, 7])
  for (const qm of ['0', '0.5 1', '0 -1', 'x 3', '1 2.2']) {
    assert.match(errors('*xyz ' + qm + '\nC 1 2 3\n*')[0].message, /다중도/)
  }
  assert.match(errors('*xyz 0 1\n*')[0].message, /빈 XYZ/)
})

test('spin parity, impossible charge, and multiplicity', () => {
  assert.deepEqual(diagnostics(hydrogen), [])
  assert.deepEqual(diagnostics('*xyz -1 1\nH 0 0 0\n*'), [])
  assert.deepEqual(diagnostics('*xyz 0 3\nO 0 0 0\n*'), [])
  for (const qm of ['0 1', '-1 2', '2 1', '0 4']) {
    assert.equal(errors(hydrogen.replace('0 2', qm)).length, 1)
  }
})

test('missing or unsupported coordinate data and unmatched delimiters', () => {
  for (const input of ['', '# comment', '! SP', '* xyzfile 0 1 water.xyz', '1\natom\nH 0 0 0']) {
    assert.equal(errors(input).length, 1)
  }
  const missingEnd = '%scf MaxIter 80\n%geom\n Constraints\n { C 0 C }\n end\n' + hydrogen.slice(0, -1)
  assert.deepEqual(errors(missingEnd).map(d => d.line), [1, 2, 6])
  assert.deepEqual(errors(hydrogen + '\n*').map(d => d.line), [4])
})

test('duplicate or invalid resource settings', () => {
  for (const config of [
    '! PAL2\n%pal nprocs 2 end', '! PAL2 PAL4', '%pal nprocs 0 end',
    '%pal nprocs 2 nprocs 4 end', '%pal end', '%maxcore 100\n%maxcore 200',
    '%maxcore 2GB', '%maxcore -8', '%maxcore 0',
  ]) assert.ok(errors(config + '\n' + hydrogen).length > 0, config)
})

test('advanced coordinate formats skip ordinary Cartesian parity checks', () => {
  for (const input of [
    '* int 0 1\nH 0 0 0 0 0 0\nH 1 0 0 0.74 0 0\n*',
    '%coords\n CTyp xyz\n Charge 0\n Mult 2\n coords\n H 0 0 {r}\n end\nend',
    '*xyz 0 1\nH(1) 0 0 0\nO(2) 0 0 1\n*',
    '*xyz 0 1\nHe 0 0 0\nH: 0 1 0\nH : 0 0 1\nX 0 0 2\nQ 0.5 0 0 3\n*',
    '*xyz 0 2\nH 0 0 0 Z = 1.5\n*',
  ]) assert.deepEqual(diagnostics(input), [])
})

test('exact coordinate overlap is a warning on the second atom', () => {
  const result = diagnostics('*xyz 0 1\nH 0 0 1.0\nH -0 0 1E0\n*')
  assert.equal(result.length, 1)
  assert.equal(result[0].level, 'warning')
  assert.equal(result[0].line, 3)
})

test('special atoms do not hide unrelated invalid rows, unfinished blocks avoid spin noise', () => {
  const input = '*xyz 0 1\nH: 0 0 0\nZz 1 0 0\nH 1.0 broken 0\n*'
  assert.deepEqual(errors(input).map(item => item.line), [3, 4])
  assert.equal(errors('*xyz 0 1\nH 0 0 0\n').length, 1)
  assert.equal(errors('*xyz 0 1\n2\nsome comment\nHe 0 0 0\n*').length, 1)
  assert.equal(errors('*xyz 0 1 trailing\nHe 0 0 0\n*').length, 1)
})

test('unit conflicts and block directives on simple keyword lines are flagged', () => {
  for (const text of ['!HF Bohrs Angs', '! HF %pal nprocs 4 end', '! HF maxcore 1000', '! nprocs 8']) {
    assert.equal(errors(text + '\n' + hydrogen).length, 1)
  }
  assert.deepEqual(diagnostics('! Bohrs # Angs\n' + hydrogen), [])
  assert.deepEqual(diagnostics('! Native-xTB2 Opt\n%basis NewGTO H "def2-TZVP" end end\n' + hydrogen), [])
})
