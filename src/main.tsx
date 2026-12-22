import {useEffect, useMemo, useRef, useState, type ReactNode} from 'react'
import {createRoot} from 'react-dom/client'
import {
  Activity, Box, ChartNoAxesCombined, ChevronRight, CircleAlert, ClipboardPaste,
  CloudCheck, CodeXml, Copy, Cpu, Download, FileCode2, FilePlus2, GitBranch, HardDrive,
  MemoryStick, Monitor, Moon, PanelLeft, Play, Save, Settings2, SlidersHorizontal, Sun, Upload, X, History,
} from 'lucide-react'
import {api, ApiError, copy, exportText, message, canStart, nodeLabel, type Doc, type Entry, type Job, type State} from './api'
import {getResources, parseAtoms, replaceCoords, toXYZ} from './chem'
import Editor from './Editor'
import Molecule from './Molecule'
import {Explorer, EntryForm, type Change} from './Explorer'
import {JobList, Results} from './Jobs'
import {Connections, Dot, PhoneSetup} from './Connections'
import Drive from './Drive'
import {diagnostics} from './diagnostics'
import {announce} from './alerts'
import {Versions} from './History'
import Followup from './Followup'
import {ImportInputs} from './Import'
import {download} from './api'
import {restoreArchive,type Archive} from './api'
import {treePaths,locationLabel} from './tracker'
import './style.css'
import './responsive.css'

type View='edit'|'jobs'|'results'|'drive'
type Modal='machines'|'alerts'|'dot'|'xyz'|'entry'|'confirm'|'check'|'batch'|'history'|'followup'|'imports'|'pair'|null
type Confirmation={title:string; text:string; button:string; danger?:boolean; proceed:()=>void}
const tabs=[['edit','입력 편집기',CodeXml],['jobs','계산 트래커',Activity],['results','결과 분석',ChartNoAxesCombined],['drive','드라이브',HardDrive]] as const
const empty:State={hub:'',workers:[],tree:[],jobs:[],settings:{gmail:'',dot:'',password:false,webhook:false,chatEnabled:false,mailEnabled:false},local:false,notices:[]}
const draftKey=(id:string)=>'orbit.draft.'+id

function Brand() {
  return <div className="brand"><img src="/orbit.svg" alt=""/>Orbit<span>ORCA 7</span></div>
}
function RemoteLogin({connect}:{connect:(token:string)=>Promise<boolean>}){
  const [mode,setMode]=useState<'code'|'key'>('code')
  const [value,setValue]=useState('')
  const [name,setName]=useState(()=>/android/i.test(navigator.userAgent)?'Android':/iPhone|iPad/.exec(navigator.userAgent)?.[0]||'')
  const [error,setError]=useState('')
  const [busy,setBusy]=useState(false)
  const pair=mode==='code'
  return <form className="form" onSubmit={async e=>{
    e.preventDefault()
    setBusy(true);setError('')
    try{
      const token=pair?(await api<{token:string}>('pair/redeem',{code:value.trim(),name:name.trim()})).token:value.trim()
      if(!/^[A-Za-z0-9_-]{32,128}$/.test(token)||!await connect(token))throw new Error('원격 접속 키 또는 허브 연결 확인 필요')
    }catch(e){setError(message(e))}
    finally{setBusy(false)}
  }}>
    <div className="oc-tabs">
      {(['code','key'] as const).map(type=><button key={type} type="button" aria-pressed={mode===type}
         onClick={()=>{setMode(type);setError('');setValue('')}}>{type==='code'?'기기 연결 코드':'원격 접속 키'}</button>)}
    </div>
    {pair?<><label>기기 이름<input placeholder="예시 · 개인 태블릿" value={name} onChange={e=>setName(e.target.value)} required maxLength={80}/></label>
      <label>연결 코드<input value={value} onChange={e=>setValue(e.target.value.replace(/\D/g,'').slice(0,8))} inputMode="numeric" pattern="[0-9]{8}" placeholder="숫자 8자리" autoComplete="one-time-code" required/></label>
      <small>허브 PC → 계산 노드 → 휴대폰·태블릿 연결 · 2분 내 입력</small></>:
      <><label>원격 접속 키<input type="password" value={value} onChange={e=>setValue(e.target.value)} required/></label>
      <small>허브 PC → 계산 노드 → 접속 키 복사</small></>}
    {error&&<div className="warning">{error}</div>}
    <button className="btn primary" disabled={busy}>{busy?'연결 중':'제어 허브 연결'}</button>
  </form>
}
function ModalBox({title,close,children}:{title:string;close:()=>void;children:ReactNode}){
  const ref=useRef<HTMLDialogElement>(null)
  useEffect(()=>{const box=ref.current!; box.showModal(); return ()=>box.close()},[])
  return <dialog ref={ref} onCancel={close} onClick={e=>{if(e.target===ref.current)close()}}>
    <div className="modal-inner"><div className="bar"><h2>{title}</h2><button className="icon" title="닫기" onClick={close}><X size={18}/></button></div>
      <div className="modal-body">{children}</div></div>
  </dialog>
}
function XYZForm({xyz,apply,notify}:{xyz:string;apply:(xyz:string)=>void;notify:(text:string)=>void}){
  const [value,setValue]=useState(xyz)
  return <div className="form">
    <div className="spread"><small>XYZ 파일 또는 원자 좌표 · Å</small>
      <label className="btn"><Upload size={14}/>파일 열기<input type="file" hidden accept=".xyz,.txt" onChange={async e=>{
        const f=e.target.files?.[0];e.target.value=''
        if(!f)return
        if(f.size>1_000_000){notify('입력 크기 제한 · 1 MB');return}
        try{setValue(await f.text())}catch(e){notify(message(e))}
      }}/></label>
    </div>
    <textarea rows={11} className="mono" aria-label="XYZ 좌표" value={value} onChange={e=>setValue(e.target.value)} spellCheck={false} onFocus={e=>e.target.select()}/>
    <div className="actions">
      <button className="btn" onClick={()=>copy(value).then(()=>notify('XYZ 복사 완료')).catch(e=>notify(message(e)))}><Copy size={14}/>복사</button>
      <button className="btn" onClick={()=>exportText(value,'geometry.xyz')}><Download size={14}/>.xyz</button>
      <button className="btn primary" onClick={()=>apply(value)}><ClipboardPaste size={15}/>좌표 적용</button>
    </div>
  </div>
}
function formula(atoms:ReturnType<typeof parseAtoms>){
  const symbols=[...new Set(atoms.map(a=>a.symbol))].sort()
  if(symbols.includes('C')) symbols.sort((a,b)=>Number(b==='C')*2+Number(b==='H')-Number(a==='C')*2-Number(a==='H'))
  return symbols.map(s=>{const n=atoms.filter(a=>a.symbol===s).length;return <span key={s}>{s}{n>1&&<sub>{n}</sub>}</span>})
}
function Batch({state,submit,defaults,target}:{state:State;submit:(ids:string[])=>Promise<void>;defaults:{cores:number;maxcore:number};target:string}){
  const files=state.tree.filter(n=>n.kind==='file')
  const paths=treePaths(state.tree)
  const [ids,setIds]=useState<string[]>([])
  const [busy,setBusy]=useState(false)
  const [error,setError]=useState('')
  return <div className="form">
    <small>{state.workers.find(w=>w.id===target)?.name||'자동 배정'} · 입력 파일의 PAL·MaxCore 우선 · 미지정 시 {defaults.cores}코어 × {defaults.maxcore} MB</small>
    <div className="spread"><strong>입력 {ids.length}개 선택</strong><button className="link" onClick={()=>setIds(ids.length?[]:files.slice(0,100).map(t=>t.id))}>{ids.length?'선택 해제':'전체 선택'}</button></div>
    <div className="batch-list">{files.map(f=><label className="batch-item" key={f.id}>
      <input type="checkbox" checked={ids.includes(f.id)} onChange={e=>setIds(e.currentTarget.checked?[...ids,f.id]:ids.filter(id=>id!==f.id))}/>
      <FileCode2 size={16}/>{f.name}<small>{locationLabel(paths.get(f.id))}</small>
    </label>)}</div>
    {error&&<div className="warning">{error}</div>}
    <button disabled={!ids.length||busy||ids.length>100} className="btn primary" onClick={async()=>{
      setBusy(true)
      try{await submit(ids)}catch(e){setError(message(e))}finally{setBusy(false)}
    }}>작업 큐에 {ids.length}건 등록</button>
  </div>
}
function App(){
  const [dark,setDark]=useState(localStorage.getItem('orbit.theme')!=='light')
  const [state,setState]=useState<State>(empty)
  const [connection,setConnection]=useState<'loading'|'connected'|'locked'|'offline'>('loading')
  const [view,setView]=useState<View>('edit')
  const [sidebar,setSidebar]=useState(false)
  const [collapsed,setCollapsed]=useState(false)
  const [modal,setModal]=useState<Modal>(null)
  const [change,setChange]=useState<Change>()
  const [confirm,setConfirm]=useState<Confirmation>()
  const [activeId,setActiveId]=useState('')
  const [conflict,setConflict]=useState(false)
  const [selected,setSelected]=useState('')
  const [doc,setDoc]=useState<Doc>()
  const [text,setText]=useState('')
  const [saving,setSaving]=useState(false)
  const [submitting,setSubmitting]=useState(false)
  const [cursor,setCursor]=useState([1,1])
  const [defaults,setDefaults]=useState({cores:2,maxcore:1500})
  const [target,setTarget]=useState('')
  const [toast,setToast]=useState('')
  const toastTimer=useRef<number>(0)
  const uploadRef=useRef<HTMLInputElement>(null)
  const [imports,setImports]=useState<File[]>([])
  const importParent=useRef<string|null>(null)
  const docRef=useRef<Doc|undefined>(undefined)
  const latest=useRef('')
  const dirty=doc?.input!==text
  const writes=useRef(Promise.resolve())
  const first=useRef(true)
  const seq=useRef(0)
  const pendingReads=useRef(0)
  const lastAlert=useRef<Set<string>|null>(null)
  const archive=useRef<Archive>({key:'',jobs:[]})
  const atoms=useMemo(()=>parseAtoms(text),[text])
  const issues=useMemo(()=>diagnostics(text),[text])
  const {cores:pal,maxcore:perCore}=useMemo(()=>getResources(text),[text])
  const cores=pal??defaults.cores, maxcore=perCore??defaults.maxcore
  const branch=state.tree.find(t=>t.id===doc?.parent)
  const activeJob=state.jobs.find(j=>j.id===selected)||state.jobs[0]
  const running=state.jobs.filter(j=>j.status==='running').length
  const ready=connection==='connected'
  const notify=(t:string)=>{setToast(t);clearTimeout(toastTimer.current); toastTimer.current=window.setTimeout(()=>setToast(''),3600)}
  const fail=(e:unknown)=>notify(message(e))
  const close=()=>setModal(null)
  const ask=(details:Confirmation)=>{setConfirm(details);setModal('confirm')}
  const form=(data:Change)=>{setChange(data);setModal('entry')}
  const fork=(name:string,input:string,parent=doc?.parent??null)=>form({kind:'file',parent,name,input})
  const fromTree=(id:string)=>{setActiveId(id); localStorage.setItem('orbit.active',id); setSidebar(false);setView('edit')}
  const goResult=(id:string)=>{setSelected(id);setView('results')}
  function update(value:string){
    latest.current=value
    setText(value)
    if (docRef.current) {
      const {id,input,revision}=docRef.current
      try {
        if(value===input) sessionStorage.removeItem(draftKey(id))
        else sessionStorage.setItem(draftKey(id),JSON.stringify({revision,value}))
      }catch{notify('브라우저 저장 공간 부족 · 서버 저장 필요')}
    }
  }
  function save(show=false){
    if(conflict)return Promise.reject(new Error('변경 충돌 · 복사본 저장 또는 서버 버전 열기'))
    const id=docRef.current?.id
    const task=writes.current.then(async()=>{
      const current=docRef.current
      if(!current||current.id!==id)return
      const input=latest.current
      if(current.input!==input){
        setSaving(true)
        try{
          const res=await api<Doc>('tree',{id,revision:current.revision,input})
          if(docRef.current?.id===id){
            docRef.current=res; setDoc(res)
            if(latest.current===input)sessionStorage.removeItem(draftKey(res.id))
            else sessionStorage.setItem(draftKey(res.id),JSON.stringify({revision:res.revision,value:latest.current}))
          }
        }catch(e){
          if(e instanceof ApiError&&(e.status===409||e.status===404))setConflict(true)
          throw e
        }finally{setSaving(false)}
      }
      if(show)notify('입력 저장 완료')
    })
    writes.current=task.catch(()=>{})
    return task
  }
  async function refresh(){
    const request=++seq.current
    pendingReads.current++
    try{
      const key=archive.current.key
      const data=await api<State>(key?'state?history='+encodeURIComponent(key):'state')
      if(seq.current!==request)return
      archive.current=restoreArchive(data,archive.current)
      setConnection('connected')
      setState(data)
      if(lastAlert.current){
        const ended=data.jobs.filter(j=>(j.ended||j.computed)&&!lastAlert.current!.has(j.id))
        if(ended.length)void announce(ended)
      }
      lastAlert.current=new Set(data.jobs.filter(j=>j.ended||j.computed).map(j=>j.id))
      if(first.current){
        if(data.local && new URLSearchParams(location.search).get('pair')==='1')setModal('pair')
        const last=localStorage.getItem('orbit.active')
        const id=data.tree.find(t=>t.id===last)?.id||data.tree.find(t=>t.kind==='file')?.id
        if(id)setActiveId(id)
        first.current=false
      }
      return true
    }catch(e){
      if(request===seq.current){
        if(e instanceof ApiError&&e.status===401){
          first.current=true
          lastAlert.current=null
          archive.current={key:'',jobs:[]}
          localStorage.removeItem('orbit.key')
          docRef.current=undefined
          latest.current=''
          setConnection('locked')
          setState(empty);setActiveId('');setDoc(undefined);setText('')
          setSidebar(false);setModal(null);setChange(undefined);setConfirm(undefined)
          setTarget('');setSelected('');setToast('');setConflict(false);setView('edit')
        }else setConnection('offline')
      }
    }finally{pendingReads.current--}
  }
  useEffect(()=>{
    function open(event:MessageEvent){
      if(event.data?.type==='open-job'&&typeof event.data.id==='string')goResult(event.data.id)
    }
    const deepLink=location.hash.match(/^#job=([a-f0-9]{32})$/)
    if(deepLink){
      goResult(deepLink[1])
      history.replaceState(null,'',location.pathname)
    }
    navigator.serviceWorker?.addEventListener('message',open)
    void refresh()
    const timer=setInterval(()=>{if(pendingReads.current===0)void refresh()},3000)
    return ()=>{clearInterval(timer);navigator.serviceWorker?.removeEventListener('message',open)}
  },[])
  const node=state.tree.find(n=>n.id===activeId)
  useEffect(()=>{
    let live=true
    if(!activeId){setDoc(undefined);docRef.current=undefined;setText('');latest.current='';return}
    const previous=docRef.current
    if(previous?.id===activeId&&(previous.revision>= (node?.revision||0)||previous.input!==latest.current||saving||conflict))return
    if(!ready)return
    api<Doc>('tree/'+activeId).then(d=>{
      if(!live||docRef.current?.id===activeId&&docRef.current.input!==latest.current)return
      setConflict(false)
      const draft=sessionStorage.getItem(draftKey(d.id))
      let value=d.input
      if(draft){
        const saved=JSON.parse(draft)
        if(saved.revision===d.revision)value=saved.value
        else if(saved.value!==d.input){value=saved.value;setConflict(true)}
        else sessionStorage.removeItem(draftKey(d.id))
      }
      docRef.current=d;setDoc(d);latest.current=value;setText(value);setCursor([1,1])
    }).catch(e=>{if(live)fail(e)})
    return ()=>{live=false}
  },[activeId,node?.revision,ready])
  useEffect(()=>{
    if(!doc||!dirty||!ready||conflict)return
    const timer=setTimeout(()=>save().catch(fail),1100)
    return ()=>clearTimeout(timer)
  },[doc,text,ready,conflict])
  useEffect(()=>{
    if(!dirty||!doc)return
    function beforeUnload(e:BeforeUnloadEvent){e.preventDefault();e.returnValue=true}
    window.addEventListener('beforeunload',beforeUnload)
    return ()=>window.removeEventListener('beforeunload',beforeUnload)
  },[dirty,doc])
  const selectFile=async(id:string)=>{try{await save();fromTree(id)}catch(e){fail(e)}}
  const exportInputs=async(folder?:Entry)=>{
    try{
      await save()
      await download('inputs/archive'+(folder?'?root='+folder.id:''),(folder?.name||'Orbit-inputs')+'.zip')
      notify('입력 ZIP 다운로드 요청 완료')
    }catch(e){fail(e)}
  }
  const chooseFiles=(parent=doc?.parent??null)=>{importParent.current=parent;uploadRef.current?.click()}
  async function edit(data:Change){
    try{
      if(!conflict)await save()
      const item=data.edit?.id===docRef.current?.id&&data.edit?docRef.current:data.edit
      const res=await api<Doc>('tree',{kind:data.kind,id:item?.id,revision:item?.revision,name:data.name,parent:data.parent,input:data.input})
      if(conflict&&doc&&!item&&data.input===latest.current){
        sessionStorage.removeItem(draftKey(doc.id))
        setConflict(false)
      }
      if(item&&item.id===docRef.current?.id){setDoc(res);docRef.current=res}
      await refresh()
      close()
      if(res.kind==='file')fromTree(res.id)
    }catch(e){fail(e)}
  }
  const remove=(item:Entry)=>ask({title:'삭제 확인',text:item.name+' 삭제 · 기존 계산 기록 유지',button:'삭제',danger:true,proceed:async()=>{
    try {
      await save()
      await api('delete',{id:item.id,revision:item.id===docRef.current?.id?docRef.current.revision:item.revision})
      sessionStorage.removeItem(draftKey(item.id))
      if(item.id===activeId)fromTree(state.tree.find(n=>n.kind==='file'&&n.id!==item.id)?.id||'')
      await refresh();notify('삭제 완료')
    }catch(e){fail(e)}
  }})
  const clone=async(item:Entry)=>{
    try{
      const value=item.id===doc?.id?text:(await api<Doc>('tree/'+item.id)).input
      form({kind:'file',name:item.name.replace(/\.inp$/i,'_copy.inp'),input:value,parent:item.parent})
    }catch(e){fail(e)}
  }
  const apply=(xyz:string)=>{
    try{
      if(doc?.id!==docRef.current?.id||text!==latest.current)throw new Error('문서 변경됨 · 좌표 적용 재시도 필요')
      update(replaceCoords(latest.current,xyz));close();setView('edit');notify('좌표 적용 완료')
    }
    catch(e){fail(e)}
  }
  async function run(force=false){
    if(submitting||!doc||doc.id!==activeId||modal&&!force)return
    if(!force&&issues.some(i=>i.level==='error')){setModal('check');return}
    setSubmitting(true)
    try{
      await save()
      const saved=docRef.current
      if(!saved||saved.id!==doc.id||saved.input!==latest.current)throw new Error('입력 변경됨 · 저장 후 재실행 필요')
      const res=await api<{id:string}>('jobs',{document:saved.id,revision:saved.revision,cores,maxcore,target})
      setSelected(res.id)
      await refresh()
      notify(saved.name+' · 작업 큐 등록 완료')
    }catch(e){fail(e)}
    finally{setSubmitting(false)}
  }
  function jobAction(job:Job){
    const retry=!!job.ended
    ask({title:retry?'계산 재실행':'계산 취소',text:job.name+(retry?' · 기존 입력 및 자원 설정 사용':' · 실행 중인 프로세스 종료 또는 대기열 제거'),
      button:retry?'재실행':'계산 취소',danger:!retry,proceed:async()=>{
        try{
          const res=await api<{id?:string}>(retry?'jobs':'cancel',retry?{retry:job.id}:{id:job.id})
          await refresh()
          if(res.id)goResult(res.id)
          notify(retry?'재실행 등록 완료':'취소 요청 완료')
        }catch(e){fail(e)}
      }})
  }
  function changeResource(kind:'cores'|'maxcore',n:number){
    const re=kind==='cores'?/(\bnprocs(?:_world)?\s*=?\s*|\bpal)(\d+)\b/i:/(%\s*maxcore\s*=?\s*)(\d+)\b/i
    if((kind==='cores'?pal:perCore)!=null){
      let changed=false
      const result=text.split(/(#[^#\n]*#?)/g).map((part,i)=>i%2||changed?part:part.replace(re,(_,prefix)=>{changed=true;return prefix+n})).join('')
      update(result)
    }else setDefaults({...defaults,[kind]:n})
  }
  const toKey=async(value:string)=>{localStorage.setItem('orbit.key',value.trim());return !!await refresh()}
  const hasSpace=state.workers.some(w=>canStart(w,cores,maxcore*cores,target))
  const toastNode=toast&&<div className="toast" role="status">{toast}<button onClick={()=>setToast('')}><X size={14}/></button></div>
  const modalTitle=modal==='history'?'저장 기록':modal==='check'?'입력 진단':modal==='batch'?'일괄 실행':modal==='dot'?'ChatGPT Dot':modal==='confirm'?confirm?.title:modal==='xyz'?'XYZ 좌표':modal==='entry'?(change?.kind==='file'?'입력 파일':'브랜치')+(change?.edit?' 관리':' 추가'):'연결 설정'
  return <div className={'app '+(dark?'dark':'light')+(collapsed?' collapsed':'')}>
    {connection==='locked'||first.current?<div className="landing">
      <div className="card form"><Brand/>{connection==='locked'?<RemoteLogin connect={toKey}/>:<><small>{connection==='offline'?'허브 연결 실패 · Orbit.cmd 실행 확인':'허브 연결 중'}</small><button className="btn" onClick={refresh}>다시 연결</button></>}</div>
    </div>:<>
      <header>
        <button className="icon side-toggle" title="파일 탐색기" onClick={()=>matchMedia('(max-width: 980px)').matches?setSidebar(!sidebar):setCollapsed(!collapsed)}><PanelLeft size={18}/></button>
        <Brand/>
        <nav>{tabs.map(([v,title,Icon])=><button key={v} className={view===v?'active':''} onClick={()=>setView(v)}>
          <Icon size={17}/>{title}{v==='jobs'&&running>0&&<span className="num">{running}</span>}</button>)}</nav>
        <div className="top-tools">
          <button className="dot-btn" title="ChatGPT Dot" onClick={()=>setModal('dot')}><span className="dot-mark"><i/><i/><i/><i/></span>
            {!!state.inbox&&<b className="num" aria-label={'허브 명령함 '+state.inbox+'건'}>{state.inbox}</b>}
            <span>ChatGPT Dot</span></button>
          <i className="divider"/>
          <button className="icon" title={dark?'라이트 모드':'다크 모드'} onClick={()=>{localStorage.setItem('orbit.theme',dark?'light':'dark');setDark(!dark)}}>{dark?<Sun size={19}/>:<Moon size={18}/>}</button>
          <button className="icon" title="연결 및 알림 설정" onClick={()=>setModal('alerts')}><Settings2 size={19}/></button>
        </div>
      </header>
      {sidebar&&<button className="scrim" aria-label="탐색기 닫기" onClick={()=>setSidebar(false)}/>}
      <aside className={sidebar?'visible':''}>
        <Explorer state={state} current={activeId} select={selectFile} change={form} machines={()=>setModal('machines')} upload={chooseFiles} backup={()=>exportInputs()} close={()=>setSidebar(false)}/>
      </aside>
      <input type="file" hidden multiple ref={uploadRef} accept=".inp,.xyz,.txt,.zip" onChange={async e=>{
        const files=Array.from(e.target.files||[]);e.target.value=''
        const f=files[0]
        if(!f)return
        try{
          const zip=files.some(item=>/\.zip$/i.test(item.name))
          if(zip&&files.length>1)throw new Error('ZIP은 한 번에 한 파일만 선택')
          if(files.length>100||files.some(item=>!/\.(inp|xyz|txt|zip)$/i.test(item.name)))throw new Error('입력 100개 이하 · .inp .xyz .txt 또는 .zip')
          if(files.reduce((total,item)=>total+item.size,0)>25*1024**2)throw new Error('합계 25 MiB 초과')
          if(!zip&&files.some(item=>item.size>1_000_000))throw new Error('파일당 최대 1 MB')
          if(zip||files.length>1){setImports(files);setModal('imports');return}
          if(f.size>1000000)throw new Error('파일 크기 제한 · 1 MB')
          const value=await f.text()
          if(value.includes('\0')||value.includes('\ufffd'))throw new Error('UTF-8 텍스트 필요')
          fork(f.name.replace(/\.(txt|xyz)$/i,'.inp'),/\.xyz$/i.test(f.name)?replaceCoords('! B3LYP def2-SVP Opt',value):value,importParent.current)
        }catch(e){fail(e)}
      }}/>
      <main className={view==='results'?'results-view':view} aria-label={tabs.find(t=>t[0]===view)?.[1]} key={view}>
        {view==='edit'?<>
          <div className="workspace">
            <section className="source">
              <div className="bar source-bar">
                <div className="filename"><FileCode2 size={17}/><strong title={doc?.name}>{doc?.name||'입력 편집기'}</strong>{dirty&&doc&&<i className="led"/>}</div>
                <div className="group">
                  <button className="icon" title="새 입력" onClick={()=>form({name:'',parent:doc?.parent||null,kind:'file'})}><FilePlus2 size={16}/></button>
                  <button className="icon" title="입력 파일 가져오기 · 여러 파일 또는 ZIP" onClick={()=>chooseFiles()}><Upload size={16}/></button>
                  <button disabled={!doc} className="icon" title="저장 기록" onClick={()=>setModal('history')}><History size={16}/></button>
                  <button disabled={!doc} className="icon" title="입력 다운로드" onClick={()=>exportText(text,doc!.name)}><Download size={16}/></button>
                  <button disabled={!doc} className="icon" title="저장 (Ctrl+S)" onClick={()=>save(true).catch(fail)}><Save size={16}/></button>
                  <i className="divider"/>
                  <button disabled={!doc} className="xyz-btn" title="XYZ 복사 · 붙여넣기" onClick={()=>setModal('xyz')}><ClipboardPaste size={15}/>XYZ</button>
                </div>
              </div>
              {conflict&&doc&&<div className="conflict">다른 기기의 변경 감지
                <button className="btn" onClick={()=>fork(doc.name.replace(/\.inp$/i,'_copy.inp'),text)}>복사본 저장</button>
                <button className="btn" onClick={()=>ask({title:'서버 버전 열기',text:'이 탭의 미저장 변경 취소',button:'서버 버전 열기',proceed:()=>{
                  sessionStorage.removeItem(draftKey(doc.id)); latest.current=doc.input;setText(doc.input);setConflict(false)
                  if(!node)fromTree(state.tree.find(t=>t.kind==='file')?.id||'')
                  else window.location.reload()
                }})}>서버 버전 열기</button>
              </div>}
              {doc&&doc.id===activeId?<div className="code-area"><Editor key={doc.id} value={text} onChange={update} dark={dark} onSave={()=>save(true).catch(fail)} onRun={run} onCursor={(l,c)=>setCursor([l,c])}/></div>
                :<div className="empty"><FileCode2 size={25}/><button className="btn" onClick={()=>form({name:'',parent:null,kind:'file'})}>새 입력 파일</button></div>}
              <div className="code-foot"><span>{!ready?<><CircleAlert size={14}/>오프라인</>:saving?'저장 중':doc&&dirty?'변경 사항 있음':<><CloudCheck size={15}/>저장됨</>}</span>
                {issues.length>0?<button className="queued" onClick={()=>setModal('check')}><CircleAlert size={14}/>진단 {issues.length}건</button>:
                  <span className="shortcut">자동완성 <kbd>Ctrl</kbd><kbd>Space</kbd></span>}<span>Ln {cursor[0]}, Col {cursor[1]}</span></div>
            </section>
            <section className="inspector">
              <div className="bar"><strong><Box size={17}/>분자 미리보기</strong>
                <div className="chem">{!!atoms.length&&<><b>{formula(atoms)}</b><i/>{atoms.length} atoms</>}</div>
              </div>
              <div className="preview"><Molecule atoms={atoms} dark={dark}/></div>
              <div className="controls">
                <div className="spread"><strong><SlidersHorizontal size={16}/>실행 설정</strong><small title="총 메모리 예약량">{maxcore*cores/1000} GB</small></div>
                <div className="host"><Monitor size={15}/><select aria-label="실행 컴퓨터" value={target} onChange={e=>setTarget(e.target.value)}>
                  <option value="">자동 배정</option>{state.workers.map(w=><option key={w.id} value={w.id}>{nodeLabel(w)}</option>)}
                </select></div>
                <div className="parameters">
                  <label><span><Cpu size={14}/> CPU 코어</span><input type="number" min={1} max={4096} value={cores||''} onChange={e=>changeResource('cores',Number(e.target.value))}/></label>
                  <label><span><MemoryStick size={14}/> MaxCore <small>MB / 코어</small></span><input type="number" min={1} value={maxcore||''} onChange={e=>changeResource('maxcore',Number(e.target.value))}/></label>
                </div>
                <button className="run" disabled={submitting||!doc||!ready||cores<=0||maxcore<=0||!text.trim()} onClick={()=>run()}>
                  <Play size={15} fill="currentColor"/>{submitting?'등록 중':hasSpace?'계산 실행':'대기열에 추가'} <kbd>Ctrl ↵</kbd>
                </button>
              </div>
            </section>
          </div>
          <JobList compact state={state} action={jobAction} select={goResult} expand={()=>setView('jobs')}/>
        </>:view==='drive'?<Drive state={state} doc={doc} input={text} dark={dark} notify={notify} fork={fork} onResult={goResult}/>:
        view==='jobs'?<JobList state={state} action={jobAction} select={goResult} batch={()=>setModal('batch')} priority={async job=>{
          try{await api('priority',{id:job.id,priority:!job.priority});await refresh()}catch(e){fail(e)}
        }}/>:
          <Results state={state} id={activeJob?.id||''} dark={dark} notify={notify} action={jobAction} select={goResult}
            refresh={refresh}
            followup={()=>{save().then(()=>{setSelected(activeJob.id);setModal('followup')}).catch(fail)}}
            fork={fork} useXYZ={xyz=>doc?ask({title:'좌표 교체',text:doc.name+' · 전하·다중도 유지 · 기존 좌표 교체 및 자동 저장',button:'적용',proceed:()=>apply(xyz)}):fork('geometry.inp',replaceCoords('! B3LYP def2-SVP Opt',xyz))}/>}
      </main>
      <footer>
        <button onClick={()=>setModal('machines')}><i className={'led '+(ready?'':'off')}/>{ready?(state.hub+' · 제어 허브'):'연결 끊김'}</button>
        <span className="foot-path"><GitBranch size={13}/>{branch?.name||'Workspace'}<ChevronRight size={11}/>{doc?.name}</span>
        <span className="version">ORCA {state.workers.find(w=>w.online)?.version||'7'}</span>
        <span>UTF-8</span>
        {!state.local&&<button onClick={()=>{localStorage.removeItem('orbit.key');location.reload()}}>연결 해제</button>}
      </footer>
    </>}
    {modal&&connection!=='locked'&&!first.current?<ModalBox key={modal} title={modal==='pair'?'휴대폰 연결':modal==='imports'?'입력 가져오기':modal==='followup'?'후속 계산 예약':modalTitle||''} close={close}>
      {modal==='pair'&&state.local?<PhoneSetup notify={notify}/>:
       modal==='imports'?<ImportInputs files={imports} tree={state.tree} parent={importParent.current} save={save} done={async result=>{
        close();setImports([]);await refresh()
        if(result.first)fromTree(result.first)
        notify('입력 '+result.count+'개 가져오기 완료'+(result.skipped?' · 제외 '+result.skipped+'개':''))
      }}/>:modal==='followup'&&activeJob?<Followup parent={activeJob} key={activeJob.id} state={state} defaults={defaults}
        save={save} done={async id=>{close();await refresh();goResult(id);notify('후속 계산 등록 완료')}}/>:
       modal==='history'&&doc?<Versions doc={doc} fork={fork} notify={notify}/>:
       modal==='check'?<div className="form">{issues.map((i,n)=><div key={n} className={i.level==='error'?'failed':'queued'}>{i.line}행 · {i.message}</div>)}
        <div className="actions"><button className="btn" onClick={()=>{close(); void run(true)}}>그대로 실행</button><button className="btn primary" onClick={close}>수정하기</button></div></div>:
       modal==='batch'?<Batch state={state} submit={async ids=>{
         await save()
         const jobs=ids.map(id=>({document:id,revision:id===docRef.current?.id?docRef.current.revision:state.tree.find(t=>t.id===id)?.revision,...defaults,target}))
         await api('batch',{jobs});close();await refresh();notify(ids.length+'건 일괄 등록 완료')
       }} defaults={defaults} target={target}/>:
       modal==='entry'&&change?<EntryForm key={change.name+change.edit?.id} data={change} tree={state.tree} save={edit} clone={clone} remove={remove} backup={exportInputs}/>:
       modal==='confirm'&&confirm?<div className="form"><p>{confirm.text}</p><div className="actions"><button className="btn" onClick={close}>닫기</button><button className={'btn '+(confirm.danger?'danger':'primary')} onClick={()=>{close();confirm.proceed()}}>{confirm.button}</button></div></div>:
       modal==='xyz'?<XYZForm xyz={atoms.length?toXYZ(atoms,doc?.name):''} apply={apply} notify={notify}/>:
       modal==='dot'?<Dot state={state} notify={notify} name={doc?.name||''} input={text} onSettings={()=>setModal('alerts')} refresh={refresh}/>:
       <Connections state={state} initial={modal==='machines'?'machines':'alerts'} refresh={async()=>{await refresh()}} notify={notify}/>}
      {toastNode}
    </ModalBox>:toastNode}
  </div>
}
createRoot(document.getElementById('root')!).render(<App/>)
if(window.isSecureContext && 'serviceWorker' in navigator && !document.querySelector('script[src^="/src/"]')){
  window.addEventListener('load',()=>{void navigator.serviceWorker.register('/sw.js',{scope:'/',updateViaCache:'none'}).catch(()=>{})})
}
