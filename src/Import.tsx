import {useState} from 'react'
import {Archive,Upload} from 'lucide-react'
import {api,type Entry,message} from './api'
import {treePaths} from './tracker'
import {replaceCoords} from './chem'

type Imported={id:string;first:string|null;count:number;skipped:number}
type Props={files:File[];tree:Entry[];parent:string|null;save:()=>Promise<void>;done:(result:Imported)=>void}

export function ImportInputs({files,tree,parent,save,done}:Props){
  const archive=files.length===1&&/\.zip$/i.test(files[0].name)
  const suggested=archive?files[0].name.replace(/\.zip$/i,''):'Inputs'
  const [branch,setBranch]=useState(parent||'')
  const [name,setName]=useState(()=>{
    let label=suggested
    for(let n=2;tree.some(node=>node.parent===parent&&node.name===label);n++)label=suggested+' '+n
    return label
  })
  const [busy,setBusy]=useState(false)
  const [error,setError]=useState('')
  const paths=treePaths(tree)
  const hasXYZ=files.some(f=>/\.xyz$/i.test(f.name))
  const submit=async()=>{
    setBusy(true)
    setError('')
    try{
      await save()
      if(archive){
        const params=new URLSearchParams({name:name.trim(),parent:branch})
        done(await api<Imported>('inputs/import?'+params,files[0]))
      }else{
        const items=[]
        for(const file of files){
          const source=await file.text()
          if(source.includes('\0')||source.includes('\ufffd'))throw new Error(file.name+' · UTF-8 텍스트 필요')
          try{
            const input=/\.xyz$/i.test(file.name)?replaceCoords('! B3LYP def2-SVP Opt',source):source
            items.push({name:file.name.replace(/\.(txt|xyz)$/i,'.inp'),input})
          }catch(e){throw new Error(file.name+' · '+message(e))}
        }
        done(await api<Imported>('inputs/multiple',{name:name.trim(),parent:branch||null,files:items}))
      }
    }catch(e){setError(message(e))}
    finally{setBusy(false)}
  }
  return <form className="form" onSubmit={e=>{e.preventDefault();void submit()}}>
    <strong>{archive?<><Archive size={16}/>{files[0].name}</>:<><Upload size={16}/>{files.length}개 파일</>}</strong>
    {archive?<small>폴더 구조·UTF-8 .inp 복원 · 입력당 1 MB · 최대 1,000항목 · ZIP 해제 후 25 MiB</small>:
      <pre className="output" style={{maxHeight:'20vh'}}>{files.map(f=>f.name).join('\n')}</pre>}
    {hasXYZ&&<small>XYZ → B3LYP def2-SVP Opt · 기본 전하 0 · 다중도 1 · 실행 전 확인 필요</small>}
    <label>새 브랜치 이름<input value={name} autoFocus maxLength={96} required onChange={e=>setName(e.target.value)}/></label>
    <label>저장 위치<select value={branch} onChange={e=>setBranch(e.target.value)}>
      <option value="">최상위</option>
      {tree.filter(item=>item.kind==='branch').map(item=><option key={item.id} value={item.id}>{[paths.get(item.id),item.name].filter(Boolean).join('/')}</option>)}
    </select></label>
    {error&&<div className="warning">{error}</div>}
    <button className="btn primary" disabled={busy||!name.trim()}>{busy?'불러오는 중':'새 브랜치로 가져오기'}</button>
  </form>
}
