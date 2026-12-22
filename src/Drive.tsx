import { useEffect, useMemo, useRef, useState } from 'react'
import { Archive, ArrowRight, ArrowUp, ChevronRight, Copy, Download, File, FileCode2, FileText, Folder, FolderOpen, FolderPlus, HardDrive, LayoutGrid, List, Pencil, RefreshCw, RotateCcw, Save, Search, Trash2, Upload, X, Box, FolderInput } from 'lucide-react'
import { api, copy, download, fileText, message, type Doc, type State } from './api'
import Molecule from './Molecule'
import {parseAtoms,replaceCoords} from './chem'
import RunDrive from './RunDrive'
import {runStem} from './runFolders'
import {jobLabel} from './tracker'
import './drive.css'

type Entry={name:string;dir:boolean;size:number;modified:number;id?:string}
type Listing={items:Entry[];total:number;free:number;base:string}
type Preview={text?:string;binary?:boolean;truncated?:boolean;normal?:boolean;xyz?:string;energy?:number;converged?:boolean}
type Operation='mkdir'|'trash'|'restore'|'move'|'save'|'export'
type Scope='files'|'runs'|'legacy'|'trash'
type Props={state:State;doc?:Doc;input:string;dark:boolean;fork:(name:string,input:string)=>void;notify:(s:string)=>void;onResult?:(id:string)=>void}
const size=(n:number)=>n<1000?n+' B':n<1e6?(n/1000).toFixed(1)+' KB':n<1e9?(n/1e6).toFixed(1)+' MB':(n/1e9).toFixed(1)+' GB'
const icon=(file:Entry)=>file.dir?Folder:/\.inp$/i.test(file.name)?FileCode2:/\.xyz$/i.test(file.name)?Box:/\.(out|log|txt)$/i.test(file.name)?FileText:File
const kind=(file:Entry)=>file.dir?'folder-icon':/\.inp$/i.test(file.name)?'inp':/\.xyz$/i.test(file.name)?'xyz':/\.out$/i.test(file.name)?'out':''
const titles={files:'내 파일',runs:'계산 기록',legacy:'기존 계산',trash:'휴지통'}
const operations={mkdir:'새 폴더',move:'이름 변경 · 이동',save:'현재 입력 저장',export:'계산 폴더로 저장',trash:'휴지통으로 이동',restore:'복원'}
const join=(path:string,name:string)=>path?path+'/'+name:name
const pathKey='orbit.drive.path'
export default function Drive({state,doc,input,dark,fork,notify,onResult}:Props){
  const [scope,setScope]=useState<Scope>('files')
  const [path,setPath]=useState(sessionStorage.getItem(pathKey)||'')
  const [listing,setListing]=useState<Listing>()
  const [file,setFile]=useState<Entry>()
  const [preview,setPreview]=useState<Preview>()
  const [operation,setOp]=useState<Operation>()
  const [name,setName]=useState('')
  const [job,setJob]=useState('')
  const [exportPath,setExportPath]=useState('')
  const [filter,setFilter]=useState('')
  const [busy,setBusy]=useState('')
  const [error,setError]=useState('')
  const [sort,setSort]=useState('name')
  const [grid,setGrid]=useState(localStorage.getItem('orbit.grid')==='yes')
  const [serial,setSerial]=useState(0)
  const [drag,setDrag]=useState(false)
  const inputRef=useRef<HTMLInputElement>(null)
  const dialog=useRef<HTMLDialogElement>(null)
  const writable=scope==='files'
  const trash=scope==='trash'
  const parts=path?path.split('/'):[]
  const available=state.jobs.filter(j=>j.ended && j.started)
  const items=(listing?.items||[]).filter(f=>f.name.toLowerCase().includes(filter.toLowerCase())).sort((a,b)=>
    Number(b.dir)-Number(a.dir)||(sort==='time'?b.modified-a.modified:sort==='size'?b.size-a.size:0)||a.name.localeCompare(b.name,'ko',{numeric:true}))
  const xyz=preview?.xyz||(/\.xyz$/i.test(file?.name||'')&&!preview?.truncated?preview?.text:'')||''
  async function copyXYZ(){
    if(!file)return
    try{
      const value=preview?.xyz||await fileText(route(file),20_000_000)
      await copy(value)
      close()
      notify('XYZ 전체 복사 완료')
    }catch(e){setError(message(e))}
  }
  const atoms=useMemo(()=>parseAtoms(xyz||(/\.inp$/i.test(file?.name||'')?preview?.text||'':'')),[file,preview,xyz])
  const route=(file:Entry,mode=file.dir?'zip':'file')=>'drive/'+mode+'?'+new URLSearchParams({scope,path:join(path,file.name)})
  const reload=()=>setSerial(s=>s+1)
  const navigate=(to:string,next=scope)=>{
    if(next==='files')sessionStorage.setItem(pathKey,to)
    setPath(to);setScope(next);setFilter('');setFile(undefined);setOp(undefined)
  }
  const getFile=(file:Entry)=>download(route(file),file.name+(file.dir?'.zip':'')).catch(e=>notify(message(e)))
  const open=(item:Entry)=>{
    if(trash){setFile(item);setOp('restore');return}
    if(item.dir)navigate(join(path,item.name))
    else{setPreview(undefined);setFile(item)}
  }
  const command=(op:Operation,item?:Entry,jobId?:string)=>{
    setFile(item);setOp(op);setError('')
    if(op==='export'){
      setJob(jobId||available[0]?.id||'')
      setExportPath(scope==='runs'?sessionStorage.getItem(pathKey)||'':path)
    }
    setName(op==='save'?doc?.name||'input.inp':op==='move'&&item?join(path,item.name):'')
  }
  const close=()=>{setOp(undefined);setFile(undefined);setError('');setPreview(undefined)}
  useEffect(()=>{
    let current=true
    setListing(undefined);setError('')
    if(scope==='runs')return
    api<Listing>('drive',{op:'list',path,scope}).then(data=>{if(current)setListing(data)}).catch(e=>{if(current)setError(message(e))})
    return ()=>{current=false}
  },[serial,scope,path])
  useEffect(()=>{
    if(file||operation)dialog.current?.showModal()
    else dialog.current?.close()
    if(!file||operation)return
    let current=true
    api<Preview>('drive',{op:'preview',scope,path:join(path,file.name)}).then(data=>{if(current)setPreview(data)}).catch(e=>{if(current)setError(message(e))})
    return ()=>{current=false}
  },[file,operation])
  const upload=async(files:File[])=>{
    if(busy||!writable||!files.length)return
    const failures:string[]=[]
    for(const [i,f] of files.entries()){
      setBusy((i+1)+' / '+files.length+' · '+f.name)
      try{
        if(f.size>512*1024**2)throw new Error('512 MiB 초과')
        await api('drive/file?'+new URLSearchParams({scope,path:join(path,f.name)}),f)
      }catch(e){failures.push(f.name+' · '+message(e))}
    }
    setBusy('');reload()
    notify(failures.length?'업로드 실패 '+failures.length+'건 · '+failures[0]:files.length+'개 업로드 완료')
  }
  const exportName=(id:string)=>{const item=available.find(j=>j.id===id);return item?runStem(item):''}
  async function submit(){
    setBusy('처리 중');setError('')
    try{
      if(operation==='save'){
        const filename=name.trim().replace(/\.inp$/i,'')+'.inp'
        await api('drive/file?'+new URLSearchParams({scope,path:join(path,filename)}),new Blob([input]))
      }else if(operation==='export'){
        const folder=name.trim()||exportName(job)
        await api('drive',{op:operation,path:exportPath,scope:'files',id:job,name:folder})
        if(scope==='runs')navigate(join(exportPath,folder),'files')
      }else await api('drive',{op:operation,path:file&&!trash?join(path,file.name):path,scope,id:file?.id,
        target:name.trim(),name:name.trim()})
      close();reload();notify('처리 완료')
    }catch(e){setError(message(e))}
    finally{setBusy('')}
  }
  const intoEditor=async()=>{
    if(!file)return
    try{
      const source=preview?.xyz||await fileText(route(file),1000000)
      const value=preview?.xyz||/\.xyz$/i.test(file.name)?replaceCoords('! B3LYP def2-SVP Opt TightSCF',source):source
      close();fork(file.name.replace(/\.(xyz|out|txt)$/i,'.inp'),value)
    }catch(e){setError(message(e))}
  }
  const changeLayout=()=>{setGrid(!grid);localStorage.setItem('orbit.grid',!grid?'yes':'no')}
  return <section className={'page drive'+(drag?' drag':'')} onDragOver={e=>{e.preventDefault();if(writable)setDrag(true)}}
    onDragLeave={e=>{if(!e.currentTarget.contains(e.relatedTarget as Node))setDrag(false)}}
    onDrop={e=>{e.preventDefault();setDrag(false);void upload(Array.from(e.dataTransfer.files))}}>
    <div className="title-row"><h1><HardDrive size={21}/> 작업 드라이브</h1>
      <small>{state.hub} {listing&&' · '+size(listing.free)+' 여유'}</small></div>
    <div className="subnav">{(['files','runs','legacy','trash'] as const).map(s=><button key={s} className={scope===s?'active':''} onClick={()=>navigate('',s)}>{titles[s]}</button>)}</div>
    {scope==='runs'?<RunDrive jobs={state.jobs} grid={grid} changeLayout={changeLayout} notify={notify}
      onResult={onResult} onExport={id=>command('export',undefined,id)}/>:<>
    <div className="drive-actions">
      {writable&&<>
        <button disabled={!!busy} className="btn primary" onClick={()=>inputRef.current?.click()}><Upload size={15}/>파일 업로드</button>
        <input type="file" hidden multiple ref={inputRef} onChange={e=>{void upload(Array.from(e.target.files||[]));e.target.value=''}}/>
        <button className="btn" onClick={()=>command('mkdir')}><FolderPlus size={15}/>새 폴더</button>
        <button className="btn" disabled={!doc} onClick={()=>command('save')}><Save size={15}/>현재 입력 저장</button>
        <button className="btn" disabled={!available.length} onClick={()=>command('export')}><FolderInput size={15}/>계산 결과 저장</button>
      </>}
      {!writable&&<small>{trash?'복원 시 원래 경로 우선':'WSL · ~/orca-cals · 읽기 전용'}</small>}
      <div className="search"><Search size={15}/><input value={filter} placeholder="현재 폴더 검색" onChange={e=>setFilter(e.target.value)}/></div>
    </div>
    <div className="drive-content">
      <div className="bar">
        <div className="crumbs">
          <button className="icon" disabled={!path} title="상위 폴더" onClick={()=>navigate(parts.slice(0,-1).join('/'))}><ArrowUp size={16}/></button>
          <button onClick={()=>navigate('')}>{titles[scope]}</button>
          {parts.map((part,i)=><button key={i} onClick={()=>navigate(parts.slice(0,i+1).join('/'))}><ChevronRight size={14}/>{part}</button>)}
        </div>
        <div className="group">
          <select aria-label="파일 정렬" value={sort} onChange={e=>setSort(e.target.value)}><option value="name">이름순</option><option value="time">최신순</option><option value="size">크기순</option></select>
          <button className="icon" title="새로고침" onClick={reload}><RefreshCw size={16}/></button>
          <button className="icon" title={grid?'목록 보기':'격자 보기'} onClick={changeLayout}>{grid?<List size={17}/>:<LayoutGrid size={16}/>}</button>
        </div>
      </div>
      {error&&!operation&&!file&&<div className="warning">{error}</div>}
      {busy&&<div className="info">{busy}</div>}
      {!items.length?<div className="drive-empty"><FolderOpen size={40}/>{listing?(filter?'검색 결과 없음':writable?'파일을 끌어 놓거나 계산 결과 저장':'폴더가 비어 있음'):error?'폴더 확인 필요':'불러오는 중'}</div>:
        <div className={grid?'drive-grid':'drive-list'}>{items.map(f=>{
          const Icon=icon(f)
          return <div className="drive-item" key={f.id||f.name}>
            <button className="drive-file" onClick={()=>open(f)} title={f.name}><Icon size={grid?35:19} className={kind(f)}/><span>{f.name}</span></button>
            <small>{f.dir?'폴더':size(f.size)}</small>
            {!grid&&<small className="modified">{new Date(f.modified*1000).toLocaleString('ko-KR',{dateStyle:'short',timeStyle:'short'})}</small>}
            <div className="group">
              {trash?<button className="icon" title="복원" onClick={()=>command('restore',f)}><RotateCcw size={16}/></button>:<>
                <button className="icon" title={f.dir?'폴더 ZIP 다운로드':'다운로드'} onClick={()=>getFile(f)}>{f.dir?<Archive size={16}/>:<Download size={16}/>}</button>
                {writable&&<>
                  <button className="icon" title="이름 변경 또는 이동" onClick={()=>command('move',f)}><Pencil size={15}/></button>
                  <button className="icon" title="휴지통으로 이동" onClick={()=>command('trash',f)}><Trash2 size={15}/></button></>}
              </>}
            </div>
          </div>
        })}</div>}
    </div>
    <div className="spread"><small>{items.length}개 항목</small><small className="drive-path">{!trash&&listing&&listing.base+(writable?'/Orbit':'')+(path?'/'+path:'')}</small></div>
    </>}
    <dialog ref={dialog} onCancel={close} onClick={e=>{if(e.target===dialog.current)close()}}>
      <div className="modal-inner">
        <div className="bar"><h2>{operation?operations[operation]:file?.name}</h2><button title="닫기" className="icon" onClick={close}><X size={18}/></button></div>
        <div className="modal-body">
          {error&&<div className="warning">{error}</div>}
          {operation?<form key={operation} className="form" onSubmit={e=>{e.preventDefault();void submit()}}>
            {operation==='export'&&<label>계산 선택<select value={job} onChange={e=>{setJob(e.target.value);setName('')}}>
              {available.map(j=><option key={j.id} value={j.id}>{jobLabel(j)} · {j.id.slice(0,8)}</option>)}</select></label>}
            {operation==='export'&&scope==='runs'&&<label>내 파일 내 저장 경로
              <input value={exportPath} onChange={e=>setExportPath(e.target.value)} placeholder="최상위 · 또는 기존 폴더 경로" maxLength={1024}/>
            </label>}
            {operation==='trash'||operation==='restore'?<p>{file?.name}</p>:<label>{operation==='move'?'내 파일 기준 경로 · 예시 Ethanol/opt.inp':operation==='save'?'입력 파일 이름':'폴더 이름'}
              <input autoFocus required={operation!=='export'} maxLength={operation==='move'?1024:160} placeholder={operation==='export'?exportName(job):''} value={name} onChange={e=>setName(e.target.value)}/></label>}
            <div className="actions"><button type="button" className="btn" onClick={close}>취소</button>
              <button className="btn primary" type="submit" disabled={!!busy}>{operations[operation]}</button></div>
          </form>:file&&<div className="form">
            {atoms.length>0&&<div className="model"><Molecule atoms={atoms} dark={dark}/></div>}
            {preview?.energy!=null&&<div className="spread"><strong>{preview.energy} Eh</strong><small>{preview.converged===false?'구조 최적화 미수렴':preview.normal?'정상 종료':'종료 미확인'}</small></div>}
            {preview?.binary?<small>바이너리 · {size(file.size)}</small>:<pre className="output">{preview?.text??'미리보기 준비 중'}</pre>}
            {preview?.truncated&&<small>일부 표시 · 전체 파일 다운로드 가능</small>}
            <div className="actions">
              <button className="btn" onClick={()=>getFile(file)}><Download size={14}/>다운로드</button>
              {(xyz||/\.xyz$/i.test(file.name))&&<button className="btn" onClick={copyXYZ}><Copy size={14}/>XYZ 복사</button>}
              {(preview?.xyz||/\.(xyz|inp|txt)$/i.test(file.name))&&<button className="btn primary" onClick={intoEditor}>새 입력으로 열기<ArrowRight size={14}/></button>}
            </div>
          </div>}
        </div>
      </div>
    </dialog>
  </section>
}
