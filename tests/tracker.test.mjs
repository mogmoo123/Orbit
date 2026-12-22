import test from 'node:test'
import assert from 'node:assert/strict'
import {branchOptions,calculationCSV,inBranch,jobLabel,treePaths} from '../src/tracker.ts'

test('nested job branch filters include descendants, never substring matches',()=>{
  const jobs=['A/a','A','AB','A/a/x',null,'','?', '상위/하위'].map(branchPath=>({branchPath,name:'same.inp'}))
  assert.deepEqual(jobs.filter(j=>inBranch(j,'/A')), [jobs[0],jobs[1],jobs[3]])
  assert.deepEqual(jobs.filter(j=>inBranch(j,'/')), [jobs[5]])
  assert.deepEqual(jobs.filter(j=>inBranch(j,'?')), [jobs[4]])
  assert.deepEqual(jobs.filter(j=>inBranch(j,'/?')), [jobs[6]])
  assert.equal(branchOptions(jobs).length, 9)
  assert.equal(jobLabel(jobs[0]), 'A/a/same.inp')
  assert.equal(jobLabel(jobs[4]), 'same.inp')
})
test('branch paths follow parent pointers',()=>{
  const paths=treePaths([{id:'1',name:'A',parent:null},{id:'3',name:'file',parent:'2'},{id:'2',parent:'1',name:'B'}])
  assert.equal(paths.get('3'),'A/B')
})
test('CSV preserves negative energies and protects text against formula execution',()=>{
  const csv=calculationCSV([{id:'test',name:'=foo,"@.inp',status:'completed',worker:'1',energy:-123.123456789123,created:1,started:10,computed:12.25,ended:17,branchPath:' -B'}],
    [{id:'1',name:'@notanexpression'}])
  assert.ok(csv.startsWith('\ufeff'))
  assert.ok(csv.includes('"\'=foo,""@.inp"'))
  assert.ok(csv.includes('"\' -B"'))
  assert.ok(csv.includes('"\'@notanexpression"'))
  assert.ok(csv.includes(',-123.123456789123,'))
  assert.ok(csv.endsWith(',2.25\r\n'))
})
