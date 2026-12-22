import test from 'node:test'
import assert from 'node:assert/strict'
import {restoreArchive,freeMemory,canStart,nodeLabel} from '../src/api.ts'

test('delta snapshots replace active jobs and preserve exact history order',()=>{
  const a={id:'1',ended:null,created:1}
  const b={id:'2',ended:3,created:2}
  const c={id:'3',ended:null,created:3}
  const archive=restoreArchive({jobs:[c,b,a],historyKey:'a'}, {key:'',jobs:[]})
  assert.deepEqual(archive.jobs,[b])
  const delta={delta:true,historyKey:'a',jobs:[c,a]}
  assert.equal(restoreArchive(delta,archive),archive)
  assert.deepEqual(delta.jobs,[c,b,a])
  assert.throws(()=>restoreArchive({delta:true,historyKey:'unknown',jobs:[]},archive))
  const fresh=restoreArchive({jobs:[],historyKey:'b'},archive)
  assert.equal(fresh.jobs.length,0)
})
test('resource preview respects both node reservation and live memory ceiling',()=>{
  const w={id:'1',name:'A',cores:8,usedCores:4,online:true,memory:16000,usedMemory:8000}
  assert.equal(freeMemory(w),8000)
  assert.ok(canStart(w,4,8000))
  assert.ok(!canStart({...w,freeMemory:7999},4,8000))
  assert.ok(!canStart({...w,paused:true},4,8000))
  assert.ok(!canStart(w,4,8000,'2'))
  assert.ok(!canStart({...w,online:false},1,500))
  assert.match(nodeLabel({...w,paused:true}),/배정 중지/)
})
