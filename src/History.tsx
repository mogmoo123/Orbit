import {useEffect, useState} from 'react'
import {Copy, FilePlus2, Download} from 'lucide-react'
import {api,copy,exportText,message,type Doc} from './api'

type Saved={revision:number;name:string;saved:number}
export function Versions({doc,fork,notify}:{doc:Doc;fork:(name:string,input:string)=>void;notify:(text:string)=>void}){
  const [versions,setVersions]=useState<Saved[]>()
  const [revision,setRevision]=useState<number>()
  const [source,setSource]=useState<string>()
  const [error,setError]=useState('')
  const prefix='history/'+doc.id
  useEffect(()=>{
    api<{entries:Saved[]}>(prefix).then(({entries})=>{
      setVersions(entries)
      setRevision(entries[0]?.revision)
    }).catch(e=>setError(message(e)))
  },[prefix])
  useEffect(()=>{
    if(!revision)return
    let live=true
    setSource(undefined)
    api<{input:string}>(prefix+'/'+revision).then(({input})=>{if(live)setSource(input)}).catch(e=>{if(live)setError(message(e))})
    return ()=>{live=false}
  },[prefix,revision])
  if(error)return <div className="warning">{error}</div>
  if(!versions?.length)return <div className="empty">{versions?'이전 버전 없음 · 입력 변경 시 최대 30개 자동 보관':'버전 확인 중'}</div>
  const name=doc.name.replace(/\.inp$/i,'_v'+revision+'.inp')
  return <div className="form">
    <label>이전 입력 · 최근 30개<select value={revision} onChange={e=>setRevision(Number(e.target.value))}>
      {versions.map(v=><option key={v.revision} value={v.revision}>v{v.revision} · {v.name} · {new Date(v.saved*1000).toLocaleString('ko-KR')}</option>)}
    </select></label>
    <pre className="output">{source??'불러오는 중'}</pre>
    {source!==undefined&&<div className="actions">
      <button className="btn" onClick={()=>copy(source).then(()=>notify('복사 완료')).catch(e=>notify(message(e)))}><Copy size={14}/>복사</button>
      <button className="btn" onClick={()=>exportText(source,name)}><Download size={14}/>.inp</button>
      <button className="btn primary" onClick={()=>fork(name,source)}><FilePlus2 size={15}/>복사본 복원</button>
    </div>}
  </div>
}
