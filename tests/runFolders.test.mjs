import test from 'node:test'
import assert from 'node:assert/strict'
import {runFiles,runFolders,runStem} from '../src/runFolders.ts'

const run=(branchPath,i,status='completed')=>({
  branchPath,id:i.toString(16).repeat(32),name:'구조.inp',status,created:i*1000,
  started:status==='queued'?null:i*1000+1,input:'! B3LYP',files:[],result:{}
})
const rows=[run('A',1),run('A/단계',2),run('A/단계/다음',3),run('AB',4),run('A',5,'failed'),
  run(null,6),run('',7,'queued'),run('경로 미상',8,'running')]
const browse=(path,filter='',status='')=>runFolders(rows,path,filter,status,'time')

test('branch hierarchy separates direct jobs, same-name matches and unknown historical branches',()=>{
  assert.deepEqual(browse('').map(r=>r.key),[
    'branch:경로 미상','unknown','branch:A','branch:AB','job:'+rows[6].id])
  assert.equal(browse('').find(r=>r.path==='A').count,4)
  assert.deepEqual(browse('A').map(r=>r.key),[
    'branch:A/단계','job:'+rows[4].id,'job:'+rows[0].id])
  assert.deepEqual(browse('A/단계').map(r=>r.name),['다음','구조.inp'])
  assert.deepEqual(browse(null).map(r=>r.job.id),[rows[5].id])
  assert.deepEqual(browse('경로 미상').map(r=>r.job.id),[rows[7].id])
})
test('search is recursive, scoped, normalized and status-aware',()=>{
  assert.deepEqual(browse('A','구조.INP'.normalize('NFD'),'completed').map(r=>r.created),[3000,2000,1000])
  assert.deepEqual(browse('','단계').map(r=>r.created),[3000,2000])
  assert.deepEqual(browse('','22222').map(r=>r.created),[2000])
  assert.equal(browse('','','failed')[0].count,1)
  assert.deepEqual(browse('A','missing'),[])
  assert.deepEqual(runFolders([], '', '', '', 'name'),[])
})
test('download basenames preserve Korean text, disambiguate repeated inputs, and fit filesystem byte limits',()=>{
  assert.equal(runStem(rows[0]),'구조_11111111')
  assert.notEqual(runStem(rows[0]),runStem(rows[4]))
  const unsafe=runStem({...rows[0],name:'.../가<나>\\?:*"\n|\0'+ '🧬'.repeat(80)+'.INP'})
  assert.doesNotMatch(unsafe,/^\.|[\\/:*?"<>|\x00-\x1f]/)
  assert.ok(Buffer.byteLength(unsafe)<240)
  assert.equal(runStem({...rows[0],name:'.inp'}),'job_11111111')
})
test('artifact list exposes actual files or the parsed XYZ fallback exactly once',()=>{
  const base={...rows[0],result:{xyz:'1\ntest\nO 0 0 0\n',converged:true}}
  assert.deepEqual(runFiles(rows[6]).map(f=>f.label),['예약 입력'])
  assert.deepEqual(runFiles(rows[4]).map(f=>f.key),['input'])
  assert.equal(runFiles(base)[1].text,base.result.xyz)
  const all=runFiles({...base,files:['output','xyz','trajectory','gbw','other','xyz']})
  assert.deepEqual(all.map(f=>f.key),['input','output','xyz','trajectory','gbw'])
  assert.equal(all[0].text,base.input)
  assert.equal(all[2].text,undefined)
  assert.equal(all[2].label,'최적화 좌표')
  assert.equal(all[3].name,'구조_11111111_trj.xyz')
})
