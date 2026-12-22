import { useEffect, useRef, useState } from 'react'
import { Activity, AlertCircle, ArrowRight, ChartSpline, Check, CheckCircle2, ChevronRight, CircleDashed, Clock3, Copy, Download, FileCode2, FileText, History, ListFilter, Monitor, RefreshCw, Search, Square, Terminal, XCircle, Network, ChevronDown, ChevronUp } from 'lucide-react'
import {api, copy, download, elapsed, exportText, labels, message, type Detail, type Job, type State, type Status} from './api'
import {Structure} from './Trajectory'
import {canStart,nodeLabel} from './api'
import Spectrum from './Spectrum'
import {branchOptions,calculationCSV,inBranch,jobLabel,locationLabel} from './tracker'
import {replaceCoords} from './chem'
import {GitBranch,FilePlus2,GitPullRequestArrow} from 'lucide-react'
import './tracker.css'

type Shared = {state: State; select:(id:string)=>void; action:(job:Job)=>void}
type ViewerProps = Shared & {id:string; dark:boolean; notify:(text:string)=>void; useXYZ:(text:string)=>void; fork:(name:string,input:string,parent?:string|null)=>void;followup:()=>void;refresh:()=>Promise<unknown>}
const titles = {running:Activity, completed:CheckCircle2, queued:Clock3, failed:AlertCircle, offline:CircleDashed, cancelled:XCircle, cancelling:Square, reserved:Clock3, uploading:RefreshCw}
const time = (stamp:number) => new Date(stamp*1000).toLocaleString('ko-KR',{month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit',hour12:false})
export function Badge({status}:{status:Status}) {
  const Icon = titles[status]
  return <span className={'badge '+status}><Icon size={13}/>{labels[status]}</span>
}

export function JobList({state,select,action,compact=false,expand,batch,priority}:{compact?:boolean;expand?:()=>void;batch?:()=>void;priority?:(job:Job)=>void}&Shared) {
  const [filter,setFilter] = useState('all')
  const [query,setQuery] = useState('')
  const [branch,setBranch] = useState('')
  const [fold,setFold] = useState(false)
  const needle=query.trim().toLowerCase()
  const matches = compact?state.jobs:state.jobs.filter(j=>inBranch(j,branch) && jobLabel(j).toLowerCase().includes(needle))
  const jobs = filter==='all'?matches:matches.filter(j=>j.status===filter)
  const count = (key:Status)=>matches.filter(j=>j.status===key).length
  return <section className={(compact?'queue':'page tracker')+(fold?' folded':'')}>
    {compact?<div className="bar queue-head">
      <button onClick={()=>setFold(!fold)}><History size={16}/><strong>최근 계산</strong><span className="num">{state.jobs.length}</span>{fold?<ChevronUp size={15}/>:<ChevronDown size={15}/>}</button>
      <button className="link" onClick={expand}>전체 보기 <ArrowRight size={14}/></button>
    </div>:<>
      <div className="title-row"><h1>계산 트래커</h1><div className="group">
        <button className="btn" disabled={!jobs.length} title={'필터 결과 '+jobs.length+'건 내보내기'} onClick={()=>exportText(calculationCSV(jobs,state.workers),'orbit-'+new Date().toISOString().slice(0,10)+'.csv')}><Download size={15}/>CSV</button>
        <button className="btn primary" onClick={batch}><FileCode2 size={15}/>일괄 실행</button>
      </div></div>
      <div className="stats">{(['running','queued','completed','failed'] as const).map(status=>{
        const Icon = titles[status]
        return <button key={status} className={'stat '+status+(filter===status?' chosen':'')} onClick={()=>setFilter(filter===status?'all':status)}>
          <span><Icon size={17}/>{labels[status]}</span><b>{count(status)}</b>
        </button>
      })}</div>
      <div className="filters"><div className="search"><Search size={16}/><input type="search" placeholder="계산 이름·경로 검색" value={query} onChange={e=>setQuery(e.target.value)}/></div>
        <div className="choice"><GitBranch size={15}/><select aria-label="브랜치 필터" value={branch} onChange={e=>setBranch(e.target.value)}>
          <option value="">전체 브랜치</option>{branchOptions(state.jobs).map(b=><option key={b.key} value={b.key}>{b.label}</option>)}
        </select></div>
        <div className="choice"><ListFilter size={15}/><select aria-label="작업 상태 필터" value={filter} onChange={e=>setFilter(e.target.value)}><option value="all">모든 상태</option>
          {Object.entries(labels).map(([k,v])=><option key={k} value={k}>{v}</option>)}</select></div>
      </div></>}
    {!fold && <div className="rows"><table>
      <thead><tr><th>계산 이름</th><th>상태</th><th className="pc">컴퓨터</th>{!compact&&<th className="cpu">CPU</th>}<th className="duration">경과 시간</th><th className="energy">에너지 (Eh)</th>{!compact&&<th className="date">등록 시각</th>}<th aria-label="작업"/></tr></thead>
      <tbody>{(compact?jobs.slice(0,5):jobs).map(job=>{
        const host = state.workers.find(w=>w.id===(job.worker||job.target))
        return <tr key={job.id} onClick={()=>select(job.id)}>
          <td><button className="job-name" title={jobLabel(job)}><FileCode2 size={15}/><span>{job.name}{!compact&&<small>{locationLabel(job.branchPath)}{job.sourceRevision?' · v'+job.sourceRevision:''}</small>}</span></button></td>
          <td>{job.status==='queued'&&job.blocked?<span className="badge queued"><GitPullRequestArrow size={13}/>선행 대기</span>:<Badge status={job.status}/>}{job.status==='queued'&&priority&&<button className={'priority '+(job.priority?'queued':'')} title={job.priority?'우선 배정 해제':'우선 배정'} onClick={e=>{e.stopPropagation();priority(job)}}>{job.priority?'★':'☆'}</button>}</td>
          <td className="pc"><div className="computer"><Monitor size={14}/>{host?.name || '자동 배정'}</div></td>
          {!compact&&<td className="cpu">{job.cores}</td>}<td className="mono duration">{elapsed(job)}</td>
          <td className="mono energy">{job.energy?.toFixed(8)??'—'}</td>{!compact&&<td className="date">{time(job.created)}</td>}
          <td><div className="rowend">{!job.ended && !job.cancel && job.status!=='uploading' && <button className="stop icon" title="계산 취소" onClick={e=>{e.stopPropagation();action(job)}}><Square size={13}/></button>}<ChevronRight size={16}/></div></td>
        </tr>
      })}</tbody></table>
      {!jobs.length&&<div className="empty"><CircleDashed size={22}/>{state.jobs.length?'조건에 맞는 계산 없음':'계산 기록 없음'}</div>}
    </div>}
  </section>
}

function EnergyChart({values}:{values:number[]}) {
  const [point,setPoint] = useState<number>()
  if (values.length<2) return null
  const min = Math.min(...values), max = Math.max(...values)
  const x = (i:number)=> 5+390*i/(values.length-1)
  const y = (n:number)=> 6+86*(max-n)/(max-min||1)
  const pts = values.map((n,i)=>x(i)+','+y(n)).join(' ')
  const active = Math.min(point??values.length-1,values.length-1)
  return <div className="chart">
    <div className="spread"><strong><ChartSpline size={16}/> 에너지 변화</strong><small>Step {active+1} · {values[active]} Eh</small></div>
    <svg viewBox="0 0 400 100" preserveAspectRatio="none" onPointerLeave={()=>setPoint(undefined)} onPointerMove={e=>{
      const rect=e.currentTarget.getBoundingClientRect()
      setPoint(Math.max(0,Math.round(((e.clientX-rect.left)/rect.width*400-5)/390*(values.length-1))))
    }}>
      <defs><linearGradient id="fill" x2="0" y2="1"><stop stopColor="currentColor" stopOpacity=".3"/><stop offset="1" stopColor="currentColor" stopOpacity=".01"/></linearGradient></defs>
      {[6,49,92].map(a=><path key={a} d={'M5 '+a+' H395'} stroke="var(--line)" strokeDasharray="4 3"/>)}
      <polygon points={'5,100 '+pts+' 395,100'} fill="url(#fill)"/>
      <polyline points={pts} fill="none" stroke="currentColor" strokeWidth="2" vectorEffect="non-scaling-stroke"/>
      <circle cx={x(active)} cy={y(values[active])} r={3} fill="currentColor"/>
    </svg>
    <div className="spread"><small>1</small><small>{values.length} steps</small></div>
  </div>
}

function Log({tail}:{tail:string}) {
  const ref=useRef<HTMLPreElement>(null)
  const end=useRef(true)
  useEffect(()=>{if (ref.current && end.current) ref.current.scrollTop=ref.current.scrollHeight},[tail])
  return <pre ref={ref} className="output" onScroll={e=>{
    const el=e.currentTarget; end.current=el.scrollHeight-el.scrollTop-el.clientHeight<20
  }}>{tail||'출력 대기 중'}</pre>
}

function Queued({state,job,notify,refresh}:{state:State;job:Job;notify:(text:string)=>void;refresh:()=>Promise<unknown>}){
  const [target,setTarget]=useState(job.target||'')
  const [busy,setBusy]=useState(false)
  const eligible=state.workers.filter(w=>!job.target||w.id===job.target)
  const reason=job.blocked?'선행 계산 성공 후 자동 배정'
    :!eligible.some(w=>w.online)?'워커 재연결 대기'
    :eligible.every(w=>!w.online||w.paused)?'온라인 워커 신규 배정 중지'
    :!eligible.some(w=>w.cores>=job.cores&&w.memory>=job.memory)?'워커 한도 초과 · 노드 변경 또는 자원 설정 확인'
    :eligible.some(w=>canStart(w,job.cores,job.memory))?'워커 배정 대기':'가용 CPU·메모리 대기'
  return <div className="queue-edit info">
    <span>대기 중 · {reason}</span>
    <div className="group">
      <select aria-label="대기 계산 배정 변경" value={target} onChange={e=>setTarget(e.target.value)}>
        <option value="">자동 배정</option>
        {state.workers.map(w=><option key={w.id} value={w.id}>{nodeLabel(w)}</option>)}
      </select>
      <button className="btn" disabled={busy||target===(job.target||'')} onClick={async()=>{
        setBusy(true)
        try{
          await api('target',{id:job.id,previous:job.target,target})
          await refresh()
          notify('실행 컴퓨터 변경 완료')
        }catch(e){notify(message(e))}finally{setBusy(false)}
      }}>변경</button>
    </div>
  </div>
}

export function Results({state,id,dark,notify,select,action,useXYZ,fork,followup,refresh}:ViewerProps) {
  const [job,setJob]=useState<Detail>()
  const [error,setError]=useState('')
  const [reload,setReload]=useState(0)
  const [tab,setTab]=useState<'results'|'log'|'input'>('results')
  const summary=state.jobs.find(j=>j.id===id)
  const status=summary?.status
  useEffect(()=>{
    if (!id) return
    let disposed=false, pending=false
    setError('')
    const load=async()=>{
      if(pending)return
      pending=true
      try{
        const data=await api<Detail>('jobs/'+id)
        if(!disposed){setJob(data);setError('')}
      }catch(e){
        if(!disposed)setError(message(e))
      }finally{pending=false}
    }
    void load()
    const timer=summary?.ended?undefined:setInterval(load,2500)
    return ()=>{disposed=true; clearInterval(timer)}
  },[id,status,reload,summary?.blocked])
  const xyz=job?.result.xyz||''
  if (!summary) return <div className="empty"><ChartSpline size={28}/>계산 기록 없음</div>
  const retry=error&&<div className="warning">{error} <button className="btn" onClick={()=>setReload(n=>n+1)}>다시 불러오기</button></div>
  if (!job||job.id!==id) return <div className="empty">{retry||'결과 불러오는 중'}</div>
  const host=state.workers.find(w=>w.id===(summary.worker||summary.target))
  const energy=job.result.energy
  const filename=job.name.replace(/\.inp$/i,'')
  const parent=state.tree.find(item=>item.id===job.document)?.parent??null
  const previous=state.jobs.find(j=>j.id===summary.dependsOn)
  const children=state.jobs.filter(j=>j.dependsOn===summary.id)
  const chainAllowed=!summary.cancel&&!['failed','cancelled'].includes(summary.finalStatus||summary.status)
  const link=(j:Job)=><button className="link" key={j.id} onClick={()=>select(j.id)} title={jobLabel(j)}>{j.name} · {labels[j.status]} · {j.id.slice(0,5)}</button>
  const files:Record<string,string>={output:'.out',xyz:'.xyz',trajectory:'_trj.xyz',gbw:'.gbw'}
  const copyValue=(t:string)=>copy(t).then(()=>notify('클립보드 복사 완료')).catch(e=>notify(message(e)))
  const freqs=job.result.frequencies?.filter(n=>n!==0)||[]
  return <section className="page results">
    <div className="title-row"><h1>결과 분석</h1>
      <select aria-label="계산 선택" value={id} onChange={e=>select(e.target.value)}>
        {state.jobs.map(j=><option key={j.id} value={j.id}>{jobLabel(j)} · {time(j.created)} · {j.id.slice(0,5)}</option>)}
      </select>
    </div>
    {retry}
    <div className="result-title">
      <div><h2>{job.name} <Badge status={summary.status}/></h2>
        <div className="details"><span><GitBranch/>{locationLabel(job.branchPath)}{job.sourceRevision?' · v'+job.sourceRevision:''}</span><span><Monitor/>{host?.name||'자동 배정'}</span><span><Network/>{job.cores} CPU · {job.memory} MB</span><span><Clock3/>{elapsed(summary)}</span></div>
      </div>
      <div className="follow-buttons">
      {chainAllowed&&<button className="btn" onClick={followup}><GitPullRequestArrow size={14}/>후속 예약</button>}
      {summary.status==='uploading'?<small>결과 동기화 중 · 자원 반환 완료</small>:<button className="btn" onClick={()=>action(summary)} disabled={!job.ended && !!summary.cancel||!!job.ended&&!!summary.blocked}>
        {job.ended?<><RefreshCw size={14}/>재실행</>:<><Square size={14}/>계산 취소</>}
      </button>}
      </div>
    </div>
    {previous&&<div className="chain-links">선행 계산 {link(previous)} · {summary.inheritXYZ?(summary.blocked?'최적화 수렴 필요':'최적화 좌표 적용'):'후속 입력 좌표 유지'}</div>}
    {!!children.length&&<div className="chain-links">후속 계산 {children.map(link)}</div>}
    {!!job.error&&<div className="warning">{job.error}</div>}
    {summary.status==='queued'&&<Queued key={summary.id+summary.target} job={summary} state={state} refresh={refresh} notify={notify}/>}
    {summary.status==='offline' && <div className="warning">워커 연결 끊김 · 중복 실행 방지 · 재연결 시 결과 동기화</div>}
    <div className="subnav">{([['results','분석',ChartSpline],['log','출력 로그',Terminal],['input','실행 입력',FileCode2]] as const).map(([key,label,Icon])=><button key={key} className={tab===key?'active':''} onClick={()=>setTab(key)}><Icon size={16}/>{label}</button>)}</div>
    {tab==='results'?<>
      <div className="result-grid">
        <div className="card energy-card">
          <small>FINAL SINGLE POINT ENERGY</small>
          <div className="energy-value">{energy??'—'} <small>Eh</small>
            {energy!=null&&<button className="icon" title="에너지 복사" onClick={()=>copyValue(String(energy))}><Copy size={15}/></button>}
          </div>
          {job.result.converged!=null&&<div className={'convergence '+(job.result.converged?'completed':'failed')}>{job.result.converged?<><Check size={16}/>구조 최적화 수렴</>:'구조 최적화 미수렴'}</div>}
          <EnergyChart values={job.result.energies||[]}/>
          {!!freqs.length&&<div className="freq"><strong>진동수 (cm⁻¹)</strong><div>{freqs.map((n,i)=><span key={i} className={n<0?'failed':''}>{n}</span>)}</div></div>}
        </div>
        <Structure job={job} dark={dark} notify={notify} useXYZ={useXYZ}/>
      </div>
      <Spectrum key={job.id} job={job}/>
      {xyz&&<div className="card xyz-block">
        <div className="bar"><strong>{job.result.converged?'최적화 좌표':'최종 좌표'} · Å</strong>
          <div className="group"><button className="btn" onClick={()=>copyValue(xyz.trimEnd().split('\n').slice(2).join('\n'))}>좌표 복사</button>
            <button className="btn" onClick={()=>copyValue(xyz)}><Copy size={14}/>XYZ 복사</button>
            <button className="icon" title="XYZ 다운로드" onClick={()=>exportText(xyz,filename+'.xyz')}><Download size={16}/></button>
            <button className="btn" title="실행 입력의 좌표 교체 후 새 파일 생성" onClick={()=>{
              try{fork(filename+'_next.inp',replaceCoords(job.input,xyz),parent)}catch(e){notify(message(e))}
            }}><FilePlus2 size={14}/>후속 입력</button>
            <button className="btn primary" title="현재 편집기에 좌표 적용" onClick={()=>useXYZ(xyz)}>편집기에 적용 <ArrowRight size={14}/></button>
          </div>
        </div><pre>{xyz}</pre>
      </div>}
    </>:tab==='log'?<>
      <div className="spread"><small>ORCA 표준 출력 · 최근 24 KB</small><button className="btn" onClick={()=>copyValue(job.tail)}><Copy size={14}/>로그 복사</button></div>
      <Log tail={job.tail}/>
    </>:<>
      <div className="spread"><small>{summary.blocked?'예약 시점 입력 · 좌표 적용 전':'실행 입력 · 자동 자원 설정 포함'}</small><button className="btn" onClick={()=>fork(filename+'_copy.inp',job.input,parent)}><FileText size={14}/>새 입력으로 열기</button></div>
      <pre className="output">{job.input}</pre>
    </>}
    <div className="downloads">
      <strong>계산 파일</strong>
      <button className="btn" onClick={()=>exportText(job.input,job.name)}><Download size={14}/>.inp</button>
      {job.files.map(f=><button key={f} className="btn" onClick={()=>download('files/'+id+'/'+f,filename+files[f]).catch(e=>notify(message(e)))}><Download size={14}/>{files[f]}</button>)}
    </div>
  </section>
}
