import {useEffect,useMemo,useState} from 'react'
import {GitPullRequestArrow, Link2} from 'lucide-react'
import {api,message,nodeLabel,type Doc,type Job,type State} from './api'
import {getResources} from './chem'
import {jobLabel,treePaths} from './tracker'

type Props={
  parent:Job; state:State; defaults:{cores:number;maxcore:number}
  save:()=>Promise<void>; done:(id:string)=>void
}
export default function Followup({parent,state,defaults,save,done}:Props) {
  const files=state.tree.filter(item=>item.kind==='file')
  const paths=useMemo(()=>treePaths(state.tree),[state.tree])
  const [id,setId]=useState('')
  const [inheritXYZ,setInheritXYZ]=useState(true)
  const [target,setTarget]=useState('')
  const [busy,setBusy]=useState(false)
  const [error,setError]=useState('')
  const [doc,setDoc]=useState<Doc>()
  const selection=files.find(f=>f.id===id)
  useEffect(()=>{
    let current=true
    setError('')
    setDoc(undefined)
    if(id)api<Doc>('tree/'+id).then(data=>{if(current)setDoc(data)}).catch(e=>{if(current)setError(message(e))})
    return ()=>{current=false}
  },[id,selection?.revision])
  const resources=getResources(doc?.input||'')
  const cores=resources.cores??defaults.cores
  const maxcore=resources.maxcore??defaults.maxcore
  return <form className="form" onSubmit={async e=>{
    e.preventDefault()
    if(!doc||busy||doc.id!==id)return
    setBusy(true);setError('')
    try{
      await save()
      const response=await api<{id:string}>('jobs',{
        dependsOn:parent.id,inheritXYZ,document:doc.id,revision:doc.revision,
        cores,maxcore,target
      })
      done(response.id)
    }catch(e){setError(message(e))}
    finally{setBusy(false)}
  }}>
    <div className="info"><Link2 size={14}/> {jobLabel(parent)} · {parent.id.slice(0,6)}</div>
    <label>후속 입력<select value={id} onChange={e=>setId(e.target.value)} required>
      <option value="">저장된 입력 선택</option>
      {files.map(f=><option key={f.id} value={f.id}>{[paths.get(f.id),f.name].filter(Boolean).join('/')} · v{f.revision}</option>)}
    </select></label>
    <label>좌표<select value={inheritXYZ?'inherit':'keep'} onChange={e=>setInheritXYZ(e.target.value==='inherit')}>
      <option value="inherit">최적화 수렴 후 최종 좌표 자동 적용</option>
      <option value="keep">선행 성공 후 후속 입력의 기존 좌표 사용</option>
    </select></label>
    <small>{inheritXYZ?'단일 * xyz 블록 · Å 단위 · 원자 종류 및 순서 일치 필요 · 후속 입력의 전하·다중도 유지':'선행 계산 성공 시에만 실행 · 좌표 변경 없음'}</small>
    <label>실행 컴퓨터<select value={target} onChange={e=>setTarget(e.target.value)}>
      <option value="">자동 배정</option>{state.workers.map(w=><option key={w.id} value={w.id}>{nodeLabel(w)}</option>)}
    </select></label>
    {doc&&<small>{cores} CPU × {maxcore} MB · 원본 보존 · 예약 시점 입력 사용</small>}
    {error&&<div className="warning">{error}</div>}
    <button className="btn primary" disabled={busy||!doc||doc.id!==id}><GitPullRequestArrow size={15}/>후속 계산 등록</button>
  </form>
}
