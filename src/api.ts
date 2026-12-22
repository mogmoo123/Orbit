export type Entry = { id:string; name:string; parent:string|null; kind:'file'|'branch'; revision:number }
export type Doc = Entry & {input:string}
export type Machine = { id:string; name:string; cores:number; memory:number; usedCores:number; usedMemory:number; version:string; seen:number; online:boolean;paused:number;freeMemory:number|null }
export function freeMemory(w:Machine) {
  return Math.max(0,Math.min(w.freeMemory??w.memory,w.memory-w.usedMemory))
}
export function canStart(w:Machine,cores:number,memory:number,target?:string|null){
  return w.online && !w.paused && (!target||target===w.id) && w.cores-w.usedCores>=cores && freeMemory(w)>=memory
}
export function nodeLabel(w:Machine) {
  return w.name+' · '+(!w.online?'오프라인':w.paused?'배정 중지':Math.max(0,w.cores-w.usedCores)+' CPU · '+(freeMemory(w)/1000).toFixed(1)+' GB 가용')
}
export type Status = 'running'|'completed'|'failed'|'queued'|'offline'|'cancelling'|'cancelled'|'reserved'|'uploading'
export type Job = {
  branchPath:string|null; sourceRevision:number|null;
  dependsOn:string|null; blocked:number; inheritXYZ:number;
  id:string; document:string; name:string; status:Status; cores:number; memory:number; target:string|null;
  worker:string|null; created:number; started:number|null; ended:number|null; computed?:number; energy:number|null; cancel:number; priority:number; finalStatus?:Status
}
export type Detail = Job & {
  input:string; result:Partial<{energy:number|null; energies:number[]; xyz:string; frequencies:number[]; converged:boolean|null; elapsed:string}>;
  tail:string; files:string[]; error:string
}
export type State = {
  tree:Entry[]; jobs:Job[]; workers:Machine[]; local:boolean; hub:string
  historyKey?:string; delta?:boolean; inbox?:number
  settings:{webhook:boolean; password:boolean; dot:string; gmail:string; chatEnabled:boolean; mailEnabled:boolean;dpapi?:boolean}
  notices:{id:number;channel:string;state:string;attempts:number}[]
}
export type Archive={key:string;jobs:Job[]}
export function restoreArchive(data:State,archive:Archive):Archive {
  if(data.delta){
    if(!archive.key||archive.key!==data.historyKey)throw new Error('계산 이력 재동기화 필요')
    data.jobs=data.jobs.length?[...data.jobs,...archive.jobs].sort((a,b)=>b.created-a.created):archive.jobs
    return archive
  }
  return {key:data.historyKey||'',jobs:data.jobs.filter(j=>j.ended!=null)}
}
export class ApiError extends Error {
  status:number
  constructor(status:number, message:string) { super(message); this.status=status }
}
async function request(path:string, body?:unknown) {
  const headers:Record<string,string> = {'X-Orbit':'1'}
  const token = localStorage.getItem('orbit.key')
  if (token) headers.Authorization = 'Bearer ' + token
  const upload=body instanceof Blob
  if (body) headers['Content-Type'] = upload?'application/octet-stream':'application/json'
  const res = await fetch('/api/'+path, {
    method: upload?'PUT':body ? 'POST':'GET', headers, body:upload?body:body ? JSON.stringify(body):undefined,
    signal: AbortSignal.timeout(/^(files|drive|inputs)\//.test(path) ? 900000 : 35000),
  })
  if (!res.ok) {
    const data = await res.json().catch(()=>null)
    throw new ApiError(res.status, data?.error || '서버 오류 · '+res.status)
  }
  return res
}
export async function api<T>(path:string,body?:unknown):Promise<T> {
  if(!body||typeof body!=='object'||!['jobs','batch','inbox/send'].includes(path))return (await request(path,body)).json()
  const key='orbit.pending.'+path
  const content=JSON.stringify(body)
  const pending=JSON.parse(sessionStorage.getItem(key)||'null')
  const requestId=pending?.content===content && Date.now()-pending.time<600_000?pending.requestId:
    Array.from(crypto.getRandomValues(new Uint8Array(16)),v=>v.toString(16).padStart(2,'0')).join('')
  sessionStorage.setItem(key,JSON.stringify({requestId,content,time:Date.now()}))
  const send=async()=>await (await request(path,{...body,requestId})).json()
  try{
    const result=await send().catch(e=>{
      if(e instanceof ApiError)throw e
      return send()
    })
    sessionStorage.removeItem(key)
    return result
  }catch(e){
    if(e instanceof ApiError&&e.status<500)sessionStorage.removeItem(key)
    throw e
  }
}
export async function fileText(path:string,maxBytes:number):Promise<string>{
  const response=await request(path)
  const limit=new Error('텍스트 불러오기 제한 · '+Math.ceil(maxBytes/1000000)+' MB')
  if(Number(response.headers.get('content-length'))>maxBytes){
    await response.body?.cancel()
    throw limit
  }
  if(!response.body)return ''
  const reader=response.body.getReader()
  const decoder=new TextDecoder()
  const parts:string[]=[]
  let bytes=0
  try{
    for(;;){
      const {value,done}=await reader.read()
      if(done)break
      bytes+=value.byteLength
      if(bytes>maxBytes){
        await reader.cancel()
        throw limit
      }
      parts.push(decoder.decode(value,{stream:true}))
    }
    return parts.join('')+decoder.decode()
  }finally{reader.releaseLock()}
}
export function saveBlob(blob:Blob,name:string) {
  const a = document.createElement('a')
  a.href = URL.createObjectURL(blob)
  a.download = name
  a.click()
  setTimeout(()=>URL.revokeObjectURL(a.href),30000)
}
export async function download(path:string,name:string) {
  saveBlob(await (await request(path)).blob(),name)
}
export function exportText(text:string,name:string) {
  saveBlob(new Blob([text],{type:'text/plain;charset=utf-8'}),name)
}
export async function copy(text:string) {
  if (navigator.clipboard) return navigator.clipboard.writeText(text)
  const field = document.createElement('textarea')
  field.style.position = 'fixed'
  field.value = text
  document.body.append(field)
  field.select()
  try {
    if (!document.execCommand('copy')) throw new Error('클립보드 접근 권한 필요')
  } finally { field.remove() }
}

export function elapsed(job:Job) {
  if (!job.started) return '—'
  const s = Math.max(0,Math.floor((job.ended || job.computed || Date.now()/1000)-job.started))
  return [Math.floor(s/3600),Math.floor(s/60)%60,s%60].map(n=>String(n).padStart(2,'0')).join(':')
}
export const labels:Record<Status,string> = {
  running:'실행 중',completed:'완료',queued:'대기 중',cancelled:'취소',failed:'실패',offline:'연결 끊김',cancelling:'취소 중',reserved:'배정 중',uploading:'결과 전송 중'
}
export function message(e:unknown) {
  return e instanceof TypeError ? '허브 연결 확인 필요' : e instanceof Error ? e.message : String(e)
}
