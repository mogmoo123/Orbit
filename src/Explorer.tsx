import {useState} from 'react'
import { ChevronDown, ChevronRight, Cpu, Ellipsis, FileCode2, FilePlus2, Folder, FolderOpen, FolderPlus, GitBranchPlus, MemoryStick, Monitor, Plus, Search, Upload, X } from 'lucide-react'
import {type Entry,type State} from './api'
import {Archive} from 'lucide-react'

export type Change = {kind:'file'|'branch'; parent:string|null; name:string; input?:string; edit?:Entry}
type Props = {
  state:State; current?:string; select:(id:string)=>void; change:(data:Change)=>void;
  machines:()=>void; upload:(parent:string|null)=>void; close:()=>void;backup:()=>void
}
export function Explorer({state,current,select,change,machines,upload,close,backup}:Props) {
  const [query,setQuery]=useState('')
  const [closed,setClosed]=useState<string[]>([])
  const [folder,setFolder]=useState<string|null>(null)
  const [last,setLast]=useState<string>()
  const {tree,workers}=state
  const active=tree.find(n=>n.id===current)
  const parent=(last===current && folder && tree.some(t=>t.id===folder))?folder:active?.parent||null
  const worker=workers.find(w=>w.online&&w.usedCores>0)||workers.find(w=>w.online&&!w.paused)||workers.find(w=>w.online)||workers[0]
  const online=workers.filter(w=>w.online).length
  const toggle=(id:string)=>setClosed(p=>p.includes(id)?p.filter(n=>n!==id):[...p,id])
  const create=(kind:Change['kind'],where=parent)=>{
    setQuery('')
    setClosed([])
    change({kind,parent:where,name:''})
  }
  function render(item:Entry,all=false):React.ReactNode {
    const dir=item.kind==='branch'
    const children=tree.filter(t=>t.parent===item.id)
    const open=!closed.includes(item.id)||!!query
    const matches=all||item.name.toLowerCase().includes(query.toLowerCase())
    const inside=children.map(t=>render(t,matches)).filter(Boolean)
    if(!matches&&!inside.length)return null
    return <li key={item.id}>
      <div className={'item '+(dir?'folder ':'')+(current===item.id?'selected':'')+(dir&&item.id===parent?' parent':'')}>
        <button className="entry" title={item.name} onClick={()=>{
          if(dir) {toggle(item.id);setFolder(item.id);setLast(current)}
          else {setFolder(null); select(item.id)}
        }}>
          {dir?<>{open?<ChevronDown size={14}/>:<ChevronRight size={14}/>}
            {open?<FolderOpen className="folder-icon" size={17}/>:<Folder className="folder-icon" size={16}/>}</>:
            <FileCode2 size={16} className="file-icon"/>}
          <span>{item.name}</span>
        </button>
        {dir&&<button title="하위 입력 추가" className="tiny add" onClick={()=>create('file',item.id)}><Plus size={14}/></button>}
        <button title={item.name+' 관리'} className="tiny" onClick={()=>change({kind:item.kind,parent:item.parent,name:item.name,edit:item})}><Ellipsis size={16}/></button>
      </div>
      {dir&&open&&<ul>{inside}</ul>}
    </li>
  }
  const nodes=tree.filter(n=>!n.parent).map(item=>render(item)).filter(Boolean)
  return <>
    <div className="explorer-head"><strong>파일 탐색기</strong>
      <div className="group">
        <button className="icon" title="입력 파일 추가" onClick={()=>create('file')}><FilePlus2 size={16}/></button>
        <button className="icon" title="브랜치 추가" onClick={()=>create('branch',null)}><FolderPlus size={17}/></button>
        <button className="icon only-mobile" title="닫기" onClick={close}><X size={17}/></button>
      </div>
    </div>
    <div className="search"><Search size={15}/><input aria-label="파일 검색" placeholder="파일 검색" value={query} onChange={e=>setQuery(e.target.value)}/>
      {query&&<button title="검색어 지우기" onClick={()=>setQuery('')}><X size={14}/></button>}
    </div>
    <div className="file-tree"><ul>{nodes}</ul>{!nodes.length&&<div className="empty">{query?'검색 결과 없음':'입력 파일 없음'}</div>}
      <div className="tree-add"><button onClick={()=>create('branch',parent)}><GitBranchPlus size={15}/>새 브랜치</button>
        <button onClick={()=>upload(parent)} title="입력 여러 개 또는 ZIP 가져오기"><Upload size={14}/>가져오기</button>
        <button title="전체 입력 ZIP 다운로드" aria-label="전체 입력 ZIP 다운로드" onClick={backup}><Archive size={15}/></button></div>
    </div>
    <div className="machines">
      <div className="spread"><strong>컴퓨터 <span className="num">{online}</span></strong>
        <button className="icon" title="컴퓨터 연결" onClick={machines}><Plus size={16}/></button></div>
      {worker?<button className="machine" onClick={machines}>
        <div className="spread"><span><Monitor size={16}/>{worker.name}{worker.paused?' · 배정 중지':''}</span><i className={'led '+(worker.online?'':'off')}/></div>
        {([['CPU',Cpu,worker.usedCores,worker.cores,''],['RAM',MemoryStick,worker.usedMemory,worker.memory,' GB']] as const).map(([label,Icon,used,total,unit])=>
          <div key={label} className="resource"><div className="spread"><span><Icon size={14}/>{label}</span><span>{unit?+(used/1000).toFixed(1):used} / {unit?+(total/1000).toFixed(1):total}{unit}</span></div>
            <div className="meter"><div style={{width:(100*used/total)+'%'}}/></div>
          </div>)}
      </button>:<button className="btn" onClick={machines}><Plus size={15}/>컴퓨터 연결</button>}
      {workers.length>1&&<button className="link all-machines" onClick={machines}>컴퓨터 {workers.length}대 모두 보기<ChevronRight size={13}/></button>}
    </div>
  </>
}

export function EntryForm({data,tree,save,remove,clone,backup}:{data:Change;tree:Entry[];save:(data:Change)=>Promise<void>;remove:(item:Entry)=>void;clone:(item:Entry)=>void;backup:(item:Entry)=>void}) {
  const [name,setName]=useState(data.name)
  const [parent,setParent]=useState(data.parent)
  const [busy,setBusy]=useState(false)
  const [template,setTemplate]=useState('water')
  const {edit,kind}=data
  const file=kind==='file'
  const options:Record<string,string>={
    water:'! B3LYP def2-SVP Opt TightSCF\n\n* xyz 0 1\n  O    0.0000    0.0000    0.0000\n  H    0.7586    0.0000    0.5043\n  H   -0.7586    0.0000    0.5043\n*\n',
    sp:'! B3LYP def2-TZVP SP TightSCF\n\n* xyz 0 1\n\n*\n',
    freq:'! B3LYP D3BJ def2-SVP Opt Freq TightSCF\n\n* xyz 0 1\n\n*\n',
    blank:''
  }
  const branches=(root:string|null=null,prefix=''):React.ReactNode=>tree.filter(n=>n.kind==='branch'&&n.parent===root&&n.id!==edit?.id)
    .flatMap(n=>[<option key={n.id} value={n.id}>{prefix+n.name}</option>,branches(n.id,prefix+n.name+' / ')])
  return <form className="form" onSubmit={async e=>{
    e.preventDefault()
    setBusy(true)
    try{await save({...data,name,parent,input:edit?undefined:data.input??(file?options[template]:'')})}finally{setBusy(false)}
  }}>
    <label>{file?'파일 이름':'브랜치 이름'}<input autoFocus required maxLength={96} placeholder={file?'molecule.inp':'예시 · Solvent'} value={name} onChange={e=>setName(e.target.value)}/></label>
    <label>상위 브랜치<select value={parent||''} onChange={e=>setParent(e.target.value||null)}><option value="">최상위</option>{branches()}</select></label>
    {file&&!edit&&data.input===undefined&&<label>입력 템플릿<select value={template} onChange={e=>setTemplate(e.target.value)}>
      <option value="water">구조 최적화 · H₂O 예제</option><option value="freq">Opt + Freq · 좌표 입력용</option>
      <option value="sp">Single Point · 좌표 입력용</option><option value="blank">빈 파일</option>
    </select></label>}
    <div className="actions">
      {edit&&<><button type="button" className="btn danger" onClick={()=>remove(edit)}>삭제</button>{file?<button type="button" className="btn" onClick={()=>clone(edit)}>복제</button>:<button type="button" className="btn" onClick={()=>backup(edit)}><Archive size={14}/>입력 ZIP</button>}</>}
      <button type="submit" className="btn primary" disabled={!name.trim()||busy}>{edit?'저장':file?'입력 생성':'브랜치 생성'}</button>
    </div>
  </form>
}
