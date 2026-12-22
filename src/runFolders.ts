import type {Detail,Job} from './api'

type Branch = {kind:'branch';key:string;path:string|null;name:string;count:number;created:number}
type Run = {kind:'job';key:string;job:Job;name:string;created:number}

const lower=(value:string)=>value.normalize('NFC').toLowerCase()

// Empty path is the virtual root. Keep historical jobs with no recorded path
// separate from real branches, including one literally named "경로 미상".
export function runFolders(jobs:Job[],path:string|null,filter:string,status:string,sort:string) {
  const needle=lower(filter.trim())
  const branches=new Map<string|null,Branch>()
  const runs:Run[]=[]
  for(const job of jobs){
    if(status && status!==job.status)continue
    const location=job.branchPath??null
    if(path!=='' && path!==location && !(path!==null && location?.startsWith(path+'/')))continue
    if(needle){
      if(!lower([location,job.name,job.id].join('/')).includes(needle))continue
    }else if(location!==path){
      const name=location===null?'경로 미상':location.slice(path?path.length+1:0).split('/')[0]
      const next=location===null?null:path?path+'/'+name:name
      const existing=branches.get(next)
      if(existing){
        existing.count++
        existing.created=Math.max(existing.created,job.created)
      }else{
        branches.set(next,{kind:'branch',key:next===null?'unknown':'branch:'+next,
          path:next,name,count:1,created:job.created})
      }
      continue
    }
    runs.push({kind:'job',key:'job:'+job.id,job,name:job.name,created:job.created})
  }
  const byName=new Intl.Collator('ko',{numeric:true})
  const compare=(a:Branch|Run,b:Branch|Run)=>
    (sort==='name'?byName.compare(a.name,b.name):0)||b.created-a.created||byName.compare(a.key,b.key)
  return [...Array.from(branches.values()).sort(compare),...runs.sort(compare)]
}

// Physical exports use the generated directory name as the basename for all
// artifacts. Restrict both character count and UTF-8 bytes for WSL and Windows.
export function runStem(job:Job) {
  let stem=job.name.replace(/\.inp$/i,'').replace(/[\\/:*?"<>|\x00-\x1f]/g,'_')
    .replace(/^[. ]+|[. ]+$/g,'')
  stem=Array.from(stem).slice(0,55).join('')
  return (stem||'job')+'_'+job.id.slice(0,8)
}

export type RunFile = {
  key:'input'|'output'|'xyz'|'trajectory'|'gbw'
  name:string
  label:string
  text?:string
}

export function runFiles(job:Detail) {
  const base=runStem(job)
  const items:RunFile[]=[{key:'input',name:base+'.inp',
    label:job.started?'실행 입력':'예약 입력',text:job.input}]
  if(job.files.includes('output'))items.push({key:'output',name:base+'.out',label:'ORCA 출력'})
  if(job.files.includes('xyz')||job.result.xyz){
    items.push({key:'xyz',name:base+'.xyz',label:job.result.converged?'최적화 좌표':'최종 좌표',
      text:job.files.includes('xyz')?undefined:job.result.xyz})
  }
  if(job.files.includes('trajectory'))items.push({key:'trajectory',name:base+'_trj.xyz',label:'최적화 경로'})
  if(job.files.includes('gbw'))items.push({key:'gbw',name:base+'.gbw',label:'파동함수'})
  return items
}
