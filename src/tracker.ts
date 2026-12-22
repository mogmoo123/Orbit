import type {Entry, Job, Machine} from './api'

export function treePaths(tree:Entry[]) {
  const nodes = new Map(tree.map(item=>[item.id,item]))
  return new Map(tree.map(item=>{
    const names:string[]=[]
    let parent = item.parent
    while (parent && names.length<tree.length) {
      const branch=nodes.get(parent)
      if(!branch)break
      names.push(branch.name)
      parent=branch.parent
    }
    return [item.id,names.reverse().join('/')]
  }))
}

export const locationLabel=(path?:string|null)=>path==null?'경로 미상':path||'최상위'

export function branchOptions(jobs:Job[]) {
  const options=new Set<string>()
  for(const job of jobs){
    const path=job.branchPath
    if(!path){options.add(path==null?'?':'/');continue}
    let current=''
    for(const name of path.split('/')){
      current+='/'+name
      options.add(current)
    }
  }
  return [...options].sort((a,b)=>a.localeCompare(b,'ko')).map(key=>({
    key, label:locationLabel(key==='?'?undefined:key.slice(1))
  }))
}

export function inBranch(job:Job,key:string) {
  if(!key)return true
  if(key==='?')return job.branchPath==null
  if(key==='/')return job.branchPath===''
  return job.branchPath!=null &&
    ('/'+job.branchPath===key || ('/'+job.branchPath).startsWith(key+'/'))
}

export function jobLabel(job: Job) {
  return (job.branchPath?job.branchPath+'/':'')+job.name
}

function cell(value:string|number|null|undefined) {
  if(value==null)return ''
  if(typeof value==='number')return Number.isFinite(value)?String(value):''
  const text=/^[\s\u0000-\u001f]*[=+@-]/u.test(value)?"'"+value:value
  return '"'+text.replaceAll('"','""')+'"'
}

export function calculationCSV(jobs:Job[],machines:Machine[]) {
  const nodes=new Map(machines.map(w=>[w.id,w.name]))
  const stamp=(n?:number|null)=>n?new Date(n*1000).toISOString():''
  const header=['작업 ID','브랜치','입력','리비전','상태','컴퓨터','CPU','메모리 (MB)','에너지 (Eh)','등록 (UTC)','시작 (UTC)','종료 (UTC)','실행 (s)']
  const rows=jobs.map(j=>{
    const end=j.computed||j.ended
    return [j.id,locationLabel(j.branchPath),j.name,j.sourceRevision,j.status,nodes.get(j.worker||j.target||''),
      j.cores,j.memory,j.energy,stamp(j.created),stamp(j.started),stamp(end),
      j.started&&end?Math.max(0,Math.round((end-j.started)*1000)/1000):null]
  })
  return '\ufeff'+[header,...rows].map(row=>row.map(cell).join(',')).join('\r\n')+'\r\n'
}
