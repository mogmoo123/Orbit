import {useEffect, useId, useState} from 'react'
import {ArrowUpRight, Check, ChevronDown, Copy, Inbox, RefreshCw} from 'lucide-react'
import {api, copy, message} from './api'
import './inbox.css'

type Command = {id:string; created:number; message:string; done:number|null}
type Props = {count:number; notify:(message:string)=>void; refresh:()=>Promise<unknown>}
const timestamp = new Intl.DateTimeFormat('ko-KR', {dateStyle:'short', timeStyle:'short', hour12:false})

function Stamp({seconds}:{seconds:number}) {
  const date = new Date(seconds*1000)
  return <time dateTime={date.toISOString()}>{timestamp.format(date)}</time>
}

function CommandRow({item, busy, notify, complete}:{
  item:Command; busy:string; notify:Props['notify']; complete:(id:string)=>void
}) {
  const [expanded,setExpanded] = useState(false)
  const body = useId()
  const preview = item.message.slice(0,160).replace(/\s+/g,' ').trim()
  const pending = item.done===null
  return <li>
    <div className="hi-meta">
      <span>수신 <Stamp seconds={item.created}/></span>
      {item.done===null ? <span className="hi-pending">미처리</span> :
        <span>처리 완료 <Stamp seconds={item.done}/></span>}
    </div>
    <button type="button" className="hi-preview" aria-expanded={expanded} aria-controls={body}
      onClick={()=>setExpanded(!expanded)}>
      <span>{expanded?'명령 접기':preview || '명령 보기'}</span>
      <ChevronDown size={15} aria-hidden="true"/>
    </button>
    <pre id={body} hidden={!expanded} tabIndex={0} aria-label="명령 전체 내용">{expanded&&item.message}</pre>
    <div className="hi-actions">
      <button type="button" className="btn" onClick={()=>copy(item.message)
        .then(()=>notify('명령 복사 완료')).catch(e=>notify(message(e)))}>
        <Copy size={14} aria-hidden="true"/>명령 복사
      </button>
      <a href="https://chatgpt.com/dots" target="_blank" rel="noopener noreferrer" aria-label="Dot 열기 · 새 탭">
        Dot 열기<ArrowUpRight size={14} aria-hidden="true"/>
      </a>
      {pending&&<button type="button" className="btn hi-complete" disabled={!!busy}
        onClick={()=>complete(item.id)}>
        <Check size={14} aria-hidden="true"/>{busy===item.id?'처리 중':'처리 완료 표시'}
      </button>}
    </div>
  </li>
}

export default function HubInbox({count, notify, refresh}:Props) {
  const container = useId()
  const [open,setOpen] = useState(count>0)
  const [items,setItems] = useState<Command[]>([])
  const [busy,setBusy] = useState('')
  const [loading,setLoading] = useState(false)
  const [error,setError] = useState('')
  const [serial,setSerial] = useState(0)
  const reload = ()=>setSerial(n=>n+1)

  useEffect(()=>{
    if(!open)return
    let current=true
    setLoading(true)
    setError('')
    api<{items:Command[]}>('inbox').then(data=>{
      if(current)setItems(data.items)
    }).catch(e=>{
      if(current)setError(message(e))
    }).finally(()=>{
      if(current)setLoading(false)
    })
    return ()=>{current=false}
  },[open,count,serial])

  async function complete(id:string) {
    if(busy)return
    setBusy(id)
    try {
      await api('inbox/complete',{id})
      notify('처리 완료 표시됨')
      await refresh()
    } catch(e) {notify(message(e))}
    finally {setBusy('');reload()}
  }

  return <section className="hub-inbox" aria-label="허브 명령함">
    <button type="button" className="hi-toggle" aria-expanded={open} aria-controls={container}
      onClick={()=>setOpen(!open)}>
      <Inbox size={16} aria-hidden="true"/>허브 명령함
      <span aria-live="polite" className={count?'hi-pending':''}>미처리 {count}건</span>
      <ChevronDown size={16} aria-hidden="true"/>
    </button>
    <div id={container} hidden={!open}>
      <div className="hi-help">
        <span>명령 복사 → Dot 열기 → 붙여넣기 · 자동 발송·실행 없음</span>
        <button type="button" className="icon" disabled={loading||!!busy} aria-label="명령함 새로고침"
          title="명령함 새로고침" onClick={reload}><RefreshCw size={14} aria-hidden="true"/></button>
      </div>
      {error&&<div className="hi-error" role="alert">{error}</div>}
      {!items.length&&!error&&<div className="hi-empty" role="status">{loading?'불러오는 중':'받은 명령 없음'}</div>}
      {!!items.length&&<ul aria-busy={loading} aria-label="미처리 명령 및 최근 처리 기록 30건">
        {items.map(item=><CommandRow key={item.id} item={item} busy={busy} notify={notify} complete={complete}/>)}
      </ul>}
    </div>
  </section>
}
