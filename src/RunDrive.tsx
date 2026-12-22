import {useEffect,useRef,useState} from 'react'
import {
  ArrowUp, Box, ChartSpline, ChevronRight, Copy, Download, File, FileCode2, FileText,
  Folder, FolderInput, FolderOpen, GitBranch, LayoutGrid, List, RefreshCw, Search,
} from 'lucide-react'
import {api,copy,download,exportText,fileText,labels,message,type Detail,type Job} from './api'
import {locationLabel} from './tracker'
import {runFiles,runFolders,type RunFile} from './runFolders'

type Props = {
  jobs:Job[]
  grid:boolean
  changeLayout:()=>void
  onResult?:(id:string)=>void
  onExport:(id:string)=>void
  notify:(s:string)=>void
}
const icons={input:FileCode2,output:FileText,xyz:Box,trajectory:Box,gbw:File}
const colors={input:'inp',output:'out',xyz:'xyz',trajectory:'xyz',gbw:''}
const stamp=(seconds:number)=>new Date(seconds*1000).toLocaleString('ko-KR',{dateStyle:'short',timeStyle:'short'})
const statusName=(job:Job)=>job.status==='queued'&&job.blocked?'선행 대기':labels[job.status]

function RunFiles({job,serial,notify,retry}:{
  job:Job;serial:number;notify:Props['notify'];retry:()=>void
}){
  const [data,setData]=useState<Detail>()
  const [error,setError]=useState('')
  const [busy,setBusy]=useState('')
  const {id,status,started,blocked,ended}=job
  useEffect(()=>{
    let alive=true
    let timer:number|undefined
    setError('')
    async function load(){
      try{
        const detail=await api<Detail>('jobs/'+id)
        if(alive){setData(detail);setError('')}
      }catch(e){if(alive)setError(message(e))}
      if(alive&&status==='uploading')timer=window.setTimeout(load,4500)
    }
    void load()
    return ()=>{alive=false;window.clearTimeout(timer)}
  },[id,status,started,blocked,ended,serial])

  async function action(file:RunFile,asCopy=false){
    const url='files/'+id+'/'+file.key
    setBusy(file.key)
    try{
      if(asCopy){
        // Preserve the tap gesture on mobile while waiting for full XYZ files.
        if(file.text!==undefined)await copy(file.text)
        else if(navigator.clipboard?.write && typeof ClipboardItem!=='undefined'){
          const text=fileText(url,20_000_000)
          const blob=text.then(value=>new Blob([value],{type:'text/plain'}))
          await navigator.clipboard.write([new ClipboardItem({'text/plain':blob})])
            .catch(async error=>{await text;throw error})
        }else await copy(await fileText(url,20_000_000))
        notify(file.name+' · 복사 완료')
      }else if(file.text!==undefined)exportText(file.text,file.name)
      else await download(url,file.name)
    }catch(e){notify(message(e))}
    finally{setBusy('')}
  }
  // A follow-up's queued snapshot changes when its parent supplies geometry.
  // Never offer the previous snapshot while the new detail is loading.
  const current=data&&data.blocked===blocked&&!!data.ended===!!ended?data:undefined
  const files=current?runFiles(current):[]
  return <>
    {error&&<div className="warning">{error} <button className="btn" onClick={retry}>다시 불러오기</button></div>}
    {!current&&!error&&<div className="drive-empty">계산 파일 불러오는 중</div>}
    {current&&<>
      {current.error&&<div className="warning">{current.error}</div>}
      {!ended&&<div className="info">{status==='uploading'?'결과 파일 동기화 중':
        status==='offline'?'워커 재연결 대기 · 연결 후 결과 동기화':
        blocked?'선행 계산 대기 · 예약 시점 입력':'계산 종료 후 결과 파일 자동 표시'}</div>}
      {ended&&!started&&!current.error&&<div className="info">실행 전 취소 · 예약 입력만 표시</div>}
      <div className="run-files">
        {files.map(file=>{
          const Icon=icons[file.key]
          return <div className="drive-item" key={file.key}>
            <button className="drive-file" title={file.name+' 다운로드'} onClick={()=>action(file)} disabled={!!busy}>
              <Icon size={19} className={colors[file.key]}/><span>{file.name}</span>
            </button>
            <small>{busy===file.key?'처리 중':file.label}</small>
            <div className="group">
              {['input','xyz','trajectory'].includes(file.key)&&<button className="btn" disabled={!!busy}
                title={file.name+' 전체 복사'} onClick={()=>action(file,true)}>
                <Copy size={14}/>{file.key==='input'?'입력':'XYZ'} 복사
              </button>}
              <button className="icon" title={file.name+' 다운로드'} onClick={()=>action(file)} disabled={!!busy}>
                <Download size={16}/>
              </button>
            </div>
          </div>
        })}
      </div>
    </>}
  </>
}

export default function RunDrive({jobs,grid,changeLayout,onExport,onResult,notify}:Props){
  const [path,setPath]=useState<string|null>('')
  const [id,setId]=useState('')
  const [filter,setFilter]=useState('')
  const [status,setStatus]=useState('')
  const [sort,setSort]=useState('time')
  const [serial,setSerial]=useState(0)
  const crumbs=useRef<HTMLDivElement>(null)
  const job=id?jobs.find(j=>j.id===id):undefined
  const items=job?[]:runFolders(jobs,path,filter,status,sort)
  const parts=path===null?['경로 미상']:path?path.split('/'):[]
  const reload=()=>setSerial(n=>n+1)
  const enter=(next:string|null)=>{
    setPath(next);setId('');setFilter('')
  }
  const open=(run:Job)=>{
    setId(run.id);setPath(run.branchPath??null);setFilter('')
  }
  useEffect(()=>{
    if(crumbs.current)crumbs.current.scrollLeft=crumbs.current.scrollWidth
  },[path,id])
  return <>
    {job?<div className="drive-actions run-actions">
      <span className={'badge '+job.status}>{statusName(job)}</span>
      <small>{stamp(job.created)} · {job.id.slice(0,8)}</small>
      {onResult&&<button className="btn" onClick={()=>onResult(job.id)}><ChartSpline size={15}/>결과 분석</button>}
      {job.ended&&job.started?<button className="btn primary" onClick={()=>onExport(job.id)}>
        <FolderInput size={15}/>내 파일에 저장
      </button>:null}
    </div>:<div className="drive-actions run-filters">
      <small>브랜치별 계산 기록 · 읽기 전용</small>
      <div className="search"><Search size={15}/><input type="search" value={filter}
        placeholder="계산 이름·경로·ID 검색" aria-label="하위 브랜치 포함 계산 검색" onChange={e=>setFilter(e.target.value)}/></div>
      <select aria-label="계산 상태" value={status} onChange={e=>setStatus(e.target.value)}>
        <option value="">모든 상태</option>
        {Object.entries(labels).map(([key,value])=><option key={key} value={key}>{value}</option>)}
      </select>
    </div>}
    <div className="drive-content run-drive" key={JSON.stringify([path,id])}>
      <div className="bar">
        <div className="crumbs" ref={crumbs}>
          <button className="icon" disabled={!job&&!parts.length} title="상위 폴더"
            onClick={()=>enter(job?path:parts.slice(0,-1).join('/'))}><ArrowUp size={16}/></button>
          <button onClick={()=>enter('')}>계산 기록</button>
          {parts.map((part,index)=><button key={index} title={part}
            onClick={()=>enter(path===null?null:parts.slice(0,index+1).join('/'))}>
            <ChevronRight size={14}/><span>{part}</span>
          </button>)}
          {job&&<button title={job.name} onClick={reload}><ChevronRight size={14}/><span>{job.name}</span></button>}
        </div>
        {job?<button className="icon" title="계산 파일 새로고침" onClick={reload}><RefreshCw size={16}/></button>:
          <div className="group">
            <select aria-label="계산 정렬" value={sort} onChange={e=>setSort(e.target.value)}>
              <option value="time">최신순</option><option value="name">이름순</option>
            </select>
            <button className="icon" title={grid?'목록 보기':'격자 보기'} onClick={changeLayout}>
              {grid?<List size={17}/>:<LayoutGrid size={16}/>}
            </button>
          </div>}
      </div>
      {job?<RunFiles key={job.id} job={job} serial={serial} retry={reload} notify={notify}/>:
        !items.length?<div className="drive-empty"><FolderOpen size={40}/>{jobs.length?'조건에 맞는 계산 없음':'계산 기록 없음'}
          {(filter||status)&&<button className="link" onClick={()=>{setFilter('');setStatus('')}}>필터 초기화</button>}
        </div>:
        <div className={grid?'drive-grid':'drive-list'}>
          {items.map(item=>{
            const run=item.kind==='job'?item.job:null
            const Icon=run?Folder:GitBranch
            const subtitle=run?[filter.trim()&&locationLabel(run.branchPath),run.sourceRevision&&'v'+run.sourceRevision,
              run.id.slice(0,8)].filter(Boolean).join(' · '):''
            return <div className="drive-item" key={item.key}>
              <button className="drive-file" title={run?[locationLabel(run.branchPath),run.name,run.id].join(' · '):item.name}
                onClick={()=>item.kind==='branch'?enter(item.path):open(item.job)}>
                <Icon size={grid?32:19} className="folder-icon"/>
                <span>{item.name}{subtitle&&<span className="run-subtitle">{subtitle}</span>}</span>
              </button>
              {item.kind==='branch'?<small>{item.count}건</small>:
                <span className={'badge '+item.job.status}>{statusName(item.job)}</span>}
              {!grid&&<small className="modified">{stamp(item.created)}</small>}
              <div className="group">
                {run&&onResult&&<button className="icon" title="결과 분석" onClick={()=>onResult(run.id)}>
                  <ChartSpline size={17}/>
                </button>}
                <button className="icon" title={item.name+' 열기'} onClick={()=>item.kind==='branch'?enter(item.path):open(item.job)}>
                  <ChevronRight size={16}/>
                </button>
              </div>
            </div>
          })}
        </div>}
    </div>
    {!job&&<small>{items.length}개 항목 · 전체 계산 {jobs.length}건</small>}
  </>
}
