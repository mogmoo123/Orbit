import { useEffect, useState } from 'react'
import { ArrowUpRight, Bell, Bot, Check, ChevronDown, Clock3, Copy, Download, KeyRound, Mail, MessagesSquare,
  Monitor, Network, RefreshCw, Send, Settings2, Smartphone, Unplug, X } from 'lucide-react'
import { api, copy, download, message, freeMemory, type State } from './api'
import './connections.css'
import {notificationState, toggleNotification} from './alerts'
import HubInbox from './HubInbox'

type Notify = (text: string) => void
type Props = { state:State, notify:Notify, refresh:()=>Promise<void>, initial:'machines'|'alerts' }

export function Connections({state, refresh, notify, initial}: Props) {
  const [tab,setTab] = useState(initial)
  return <div className="oc-connect">
    <div className="oc-tabs">
      <button type="button" aria-pressed={tab === 'machines'} onClick={() => setTab('machines')}>
        <Network size={16}/> 계산 노드
      </button>
      <button type="button" aria-pressed={tab === 'alerts'} onClick={() => setTab('alerts')}>
        <Bell size={16}/> 알림 · Dot
      </button>
    </div>
    <div hidden={tab !== 'machines'}><Machines state={state} notify={notify} refresh={refresh} visible={tab === 'machines'}/></div>
    <div hidden={tab !== 'alerts'}><Alerts state={state} refresh={refresh} notify={notify}/></div>
  </div>
}

function Help({url, label}: {url:string, label:string}) {
  return <a className="oc-link" target="_blank" rel="noopener noreferrer" href={url}>
    {label}<ArrowUpRight size={12}/>
  </a>
}

function Command({value, notify, disabled}: {value:string, notify:Notify, disabled?:boolean}) {
  return <div className="oc-code">
    <code>{value}</code>
    <button type="button" title="명령어 복사" aria-label="명령어 복사" disabled={disabled}
      onClick={() => copy(value).then(() => notify('명령어 복사 완료')).catch(e => notify(message(e)))}>
      <Copy size={14}/>
    </button>
  </div>
}

type Device = {id:string, name:string, created:number}
type PairCode = {code:string, expires:number}

export function PhoneSetup({notify}:{notify:Notify}) {
  const [qr,setQR] = useState<string|null>()
  useEffect(() => {
    let open = true
    api<{qr:string|null}>('pair/qr').then(data => {if(open)setQR(data.qr)})
      .catch(() => {if(open)setQR(null)})
    return () => {open=false}
  },[])
  return <div className="oc-connect">
    <div className="oc-phone">
      {qr ? <img src={'data:image/png;base64,'+qr} alt="Orbit 비공개 HTTPS 접속 주소 QR 코드"/> :
        <span className="oc-note">{qr===null?'Orbit-Connect 폴더 → Connect.cmd에서 HTTPS 주소 확인':'QR 불러오는 중'}</span>}
      <div>
        <strong>1 · 휴대폰 Tailscale 연결</strong>
        <p>PC와 같은 계정 로그인 후 VPN 연결 승인</p>
        <strong>2 · 휴대폰 카메라로 QR 스캔</strong>
        <p>브라우저에서 Orbit 열기 · Android 앱 설치 시 앱 실행</p>
        <strong>3 · 아래 코드 발급</strong>
        <p>휴대폰에서 최초 1회 등록 · 연결 후 홈 화면에 추가</p>
      </div>
    </div>
    <Pairing notify={notify}/>
  </div>
}

function Pairing({notify}:{notify:Notify}) {
  const [ticket,setTicket] = useState<PairCode>()
  const [remaining,setRemaining] = useState(0)
  const [devices,setDevices] = useState<Device[]>()
  const [expanded,setExpanded] = useState(false)
  const [confirm,setConfirm] = useState('')
  const [busy,setBusy] = useState(false)
  const [feedback,setFeedback] = useState('')
  const [listError,setListError] = useState('')
  const [revision,setRevision] = useState(0)

  useEffect(() => {
    if (!ticket) return
    const tick = () => {
      const seconds = Math.ceil(ticket.expires-Date.now()/1000)
      if (seconds > 0) setRemaining(Math.min(seconds,120))
      else { setTicket(undefined); setFeedback('코드 만료 · 재발급 필요') }
    }
    const timer = setInterval(tick,1000)
    document.addEventListener('visibilitychange',tick)
    return () => { clearInterval(timer); document.removeEventListener('visibilitychange',tick) }
  }, [ticket])

  useEffect(() => {
    if (!expanded && !ticket) return
    let stopped = false, timer:number | undefined
    async function load() {
      try {
        const response = await api<{devices:Device[]}>('pair/devices')
        if (stopped) return
        setListError('')
        setDevices([...response.devices].sort((a,b) => b.created-a.created))
        const added = ticket && response.devices.find(d => d.created >= ticket.expires-120)
        if (added) {
          setTicket(undefined)
          setFeedback(added.name+' · 기기 연결 완료')
          setExpanded(true)
          return
        }
      } catch (e) {
        if (!stopped) setListError(message(e))
      }
      if (!stopped && ticket) timer = window.setTimeout(load,3000)
    }
    void load()
    return () => { stopped = true; window.clearTimeout(timer) }
  }, [expanded,ticket,revision])

  async function issue() {
    setBusy(true)
    setFeedback('')
    setTicket(undefined)
    setConfirm('')
    try {
      const data = await api<PairCode>('pair/issue',{})
      const seconds = Math.min(120, Math.ceil(data.expires-Date.now()/1000))
      if (!data.code || !(seconds > 0)) throw new Error('코드 만료 · 허브 시간 확인 필요')
      setRemaining(seconds)
      setTicket(data)
    } catch(e) { notify(message(e)) }
    finally { setBusy(false) }
  }
  async function revoke(device:Device) {
    setBusy(true)
    try {
      await api('pair/revoke',{id:device.id})
      setDevices(items => items?.filter(d => d.id !== device.id))
      setFeedback(device.name+' · 접속 권한 해제 완료')
      setConfirm('')
      setRevision(r => r+1)
    } catch(e) { notify(message(e)) }
    finally { setBusy(false) }
  }

  return <div className="oc-pair">
    <div className="oc-row">
      <strong><Smartphone size={16}/>휴대폰·태블릿 연결</strong>
      {ticket ? <button type="button" className="oc-text" onClick={() => setTicket(undefined)}>
        <X size={14}/>코드 숨기기
      </button> : <button type="button" className="btn primary" disabled={busy} onClick={issue}>코드 발급</button>}
    </div>
    <div className="oc-note">새 기기의 로그인 화면에 8자리 일회용 코드 입력 · 2분 이내</div>
    {ticket && <div className="oc-otp">
      <code dir="ltr">{ticket.code}</code>
      <span role="timer" aria-label="코드 유효 시간"><Clock3 size={13}/>{Math.floor(remaining/60)}:{String(remaining%60).padStart(2,'0')}</span>
      <div className="oc-actions">
        <button type="button" className="icon" aria-label="일회용 코드 복사" title="일회용 코드 복사"
          onClick={() => copy(ticket.code).then(() => notify('일회용 코드 복사 완료')).catch(e => notify(message(e)))}><Copy size={15}/></button>
        <button type="button" className="icon" aria-label="코드 재발급" title="코드 재발급" disabled={busy} onClick={issue}><RefreshCw size={15}/></button>
      </div>
    </div>}
    {feedback && <div className="oc-note" role="status">{feedback}</div>}
    <div className="oc-row">
      <button type="button" className="oc-text oc-devices-toggle" aria-expanded={expanded}
        onClick={() => { setExpanded(!expanded); setConfirm('') }}>
        <ChevronDown size={14}/>연결 기기 관리{devices ? ' ('+devices.length+')' : ''}
      </button>
      {expanded && <button type="button" className="oc-text" disabled={busy}
        onClick={() => setRevision(r => r+1)}><RefreshCw size={12}/>새로고침</button>}
    </div>
    {expanded && <div className="oc-devices">
      {listError ? <div className="oc-warning" role="alert">{listError}</div> :
        !devices?.length && <span className="oc-note">{devices ? '등록 기기 없음' : '기기 목록 불러오는 중…'}</span>}
      {devices?.map(device => <div className="oc-row" key={device.id}>
        <div><strong><bdi>{device.name}</bdi></strong>
          <div className="oc-note">{new Date(device.created*1000).toLocaleString('ko-KR')} 등록</div>
        </div>
        {confirm === device.id ? <div className="oc-actions">
          <button type="button" className="oc-text" disabled={busy} onClick={() => setConfirm('')}>취소</button>
          <button type="button" className="btn danger" disabled={busy} onClick={() => revoke(device)}>접속 권한 해제</button>
        </div> : <button type="button" className="oc-text" aria-label={device.name+' 연결 해제'} disabled={busy}
          onClick={() => setConfirm(device.id)}><Unplug size={13}/>연결 해제</button>}
      </div>)}
    </div>}
  </div>
}

function Machines({state,notify,refresh,visible}: Pick<Props,'state'|'notify'|'refresh'> & {visible:boolean}) {
  const [address,setAddress] = useState(() => typeof window !== 'undefined' && location.protocol === 'https:' ? location.origin : '')
  const [busy,setBusy] = useState(false)
  const host = address.trim().replace(/\/$/,'')
  const valid = /^https:\/\/[a-z0-9][a-z0-9.-]*(?::\d{1,5})?$/i.test(host)
  async function copyKey(kind:'owner'|'worker') {
    if (!state.local || busy) return
    setBusy(true)
    try {
      const keys = await api<{owner:string,worker:string}>('keys')
      if (!navigator.clipboard) throw new Error('클립보드 접근 권한 필요')
      await copy(keys[kind])
      notify((kind === 'owner' ? '접속 키' : '워커 키')+' 복사 완료')
    } catch (e) { notify(message(e)) }
    finally { setBusy(false) }
  }
  return <div className="oc-stack">
    <section>
      <div className="oc-row">
        <strong>워커 {state.workers.filter(w => w.online).length}대 연결</strong>
        <span className="oc-note">예약량 / 할당 한도</span>
      </div>
      {!state.workers.length && <div className="oc-note">워커 대기 중 · WSL 및 ORCA 경로 확인</div>}
      {state.workers.map(w => <div className="oc-machine" key={w.id}>
        <div className="oc-row">
          <strong><Monitor size={15}/><span>{w.name}</span></strong>
          <span className={w.online ? 'oc-online' : 'oc-note'} title={new Date(w.seen*1000).toLocaleString('ko-KR')}>
            {w.online ? '온라인' : '오프라인'}
          </span>
        </div>
        <div className="oc-meta">
          <span>ORCA {w.version === 'unknown' ? '버전 미확인' : w.version}</span>
          <span>CPU {w.usedCores} / {w.cores}</span>
          <span>RAM {w.usedMemory.toLocaleString()} / {w.memory.toLocaleString()} MB</span>
        </div>
        <div className="oc-row">
          <span className="oc-note">{w.paused?'새 작업 배정 중지':w.online?'추가 예약 가능 · '+freeMemory(w).toLocaleString()+' MB':'재연결 대기'}</span>
          <button className="oc-text" disabled={busy} title="기존 계산 유지" onClick={async()=>{
            setBusy(true)
            try{
              await api('node',{id:w.id,paused:!w.paused})
              await refresh()
              notify(w.name+(w.paused?' · 새 작업 배정 재개':' · 새 작업 배정 중지 · 기존 계산 유지'))
            }catch(e){notify(message(e))}finally{setBusy(false)}
          }}>{w.paused?'배정 재개':'신규 배정 중지'}</button>
        </div>
      </div>)}
    </section>
    <section>
      <div className="oc-row">
        <strong>원격 접속</strong>
        <Help url="https://tailscale.com/docs/reference/tailscale-cli/serve" label="Tailscale Serve"/>
      </div>
      <div className="oc-note">{state.hub} 단일 제어 허브 · Tailscale Personal 무료 개인용<br/>PC의 Orbit-Connect 폴더 → Connect.cmd에서 HTTPS 연결 확인</div>
      <div className="oc-note">휴대폰 → 동일 Tailscale 계정 로그인·VPN 연결 → Orbit 앱 실행 또는 Phone.html QR 스캔 → 최초 1회 기기 연결</div>
      {state.local ? <a className="oc-link" href="/?pair=1" target="_blank" rel="noopener noreferrer">휴대폰 연결 QR 열기 <ArrowUpRight size={13}/></a> :
        <button className="btn" onClick={()=>download('android.apk','Orbit-Android.apk').catch(e=>notify(message(e)))}>
          <Download size={14}/>Android 앱 다운로드</button>}
      {state.local && visible && <Pairing notify={notify}/>}
      {state.local ? <div className="oc-actions">
        <button type="button" className="btn" disabled={busy} onClick={() => copyKey('owner')}><KeyRound size={14}/>접속 키 복사</button>
        <button type="button" className="btn" disabled={busy} onClick={() => copyKey('worker')}><Copy size={14}/>워커 키 복사</button>
      </div> : <div className="oc-note"><KeyRound size={13}/> 접속 키·워커 키 복사 · 허브 PC의 로컬 화면 전용</div>}
    </section>
    <section>
      <div className="oc-row">
        <strong>워커 추가</strong>
        <button type="button" className="btn" onClick={() => download('worker.py','worker.py').catch(e => notify(message(e)))}>
          <Download size={14}/>worker.py
        </button>
      </div>
      <div className="oc-note">다른 PC의 WSL 또는 Linux · Python 3.10 이상 및 ORCA 필요</div>
      <div className="oc-note">바탕화면 Orbit-Worker.zip → 추가 PC에서 압축 해제 → Installer.cmd → HTTPS 주소와 워커 키 입력</div>
      <div className="oc-note">수동 설치 · 워커 키를 <code>~/worker.token</code>에 한 줄로 저장 후 <code>worker.py</code> 폴더에서 실행</div>
      <input type="url" value={address} onChange={e => setAddress(e.target.value)} aria-label="허브 HTTPS 주소"
        placeholder="https://pc1.example.ts.net" autoCapitalize="none" spellCheck={false}/>
      <Command value={`python3 worker.py --hub ${valid ? host : 'https://…'} --token-file ~/worker.token`}
        notify={notify} disabled={!valid}/>
      {!valid && <div className="oc-note">Tailscale Serve의 HTTPS 주소 입력 후 명령어 복사</div>}
    </section>
  </div>
}

type Changes = Partial<Omit<State['settings'],'webhook'|'password'> & {
  webhook:string, password:string, clearChat:boolean, clearMail:boolean
}>

function Alerts({state,notify,refresh}: Omit<Props,'initial'>) {
  const [browser,setBrowser]=useState(notificationState)
  const [changes,setChanges] = useState<Changes>({})
  const [busy,setBusy] = useState('')
  const saved = state.settings
  const draft = {...saved, webhook:'', password:'', ...changes}
  const dirty = Object.keys(changes).length > 0
  const update = (patch: Changes) => setChanges(prev => ({...prev,...patch}))
  async function save() {
    setBusy('save')
    try {
      await api('settings',changes)
      setChanges({})
      await refresh()
      notify('연결 설정 저장 완료')
    } catch(e) { notify(message(e)) }
    finally { setBusy('') }
  }
  async function test(channel:'mail'|'chat') {
    setBusy(channel)
    try {
      await api('test',{channel})
      notify((channel === 'chat' ? 'Google Chat' : 'Gmail')+' 테스트 발송 완료')
    } catch(e) { notify(message(e)) }
    finally { setBusy('') }
  }
  function channelHeader(channel:'mail'|'chat') {
    const chat = channel === 'chat'
    const label = chat ? 'Google Chat' : 'Gmail'
    const active = chat ? draft.chatEnabled : draft.mailEnabled
    const clearing = chat ? draft.clearChat : draft.clearMail
    const connected = chat ? saved.webhook : saved.password || saved.gmail
    return <div className="oc-row">
      <strong>{chat ? <MessagesSquare size={16}/> : <Mail size={16}/>}{label}</strong>
      <div className="oc-actions">
        {connected && <button type="button" className="oc-text" aria-label={label+(clearing ? ' 해제 취소' : ' 등록 해제')}
          onClick={() => update(chat ? {clearChat:!clearing} : {clearMail:!clearing})}>
          {clearing ? '해제 취소' : <><Unplug size={13}/>등록 해제</>}
        </button>}
        <button type="button" className="oc-text" aria-label={label+' 테스트 발송'}
          disabled={dirty || !active} title="알림 활성화 및 저장 후 테스트 발송" onClick={() => test(channel)}>
          {busy === channel ? '전송 중…' : '테스트 발송'}
        </button>
        <button type="button" role="switch" aria-label={label+' 종료 알림'} className="oc-switch"
          aria-checked={!!active && !clearing} disabled={clearing}
          onClick={() => update(chat ? {chatEnabled:!active} : {mailEnabled:!active})}/>
      </div>
    </div>
  }
  return <fieldset className="oc-stack" disabled={!!busy}>
    <div className="oc-note">계산 완료·실패·취소 시 선택한 채널로 작업명·상태·최종 에너지 전송</div>
    <section>
      <div className="oc-row">
        <strong><Bell size={16}/>이 기기 알림</strong>
        <button type="button" role="switch" aria-label="이 기기 알림" aria-checked={browser} className="oc-switch"
          onClick={()=>toggleNotification().then(setBrowser).catch(e=>notify(message(e)))}/>
      </div>
      <div className="oc-note">브라우저·앱이 열려 있는 동안 작업명·종료 상태 표시 · 별도 계정 불필요</div>
    </section>
    <section>
      {channelHeader('chat')}
      {draft.clearChat ? <div className="oc-warning">저장 시 웹훅 삭제 · Google Chat 알림 해제</div> : <>
        <input type="password" autoComplete="new-password" aria-label="Google Chat 수신 웹훅 URL"
          value={draft.webhook} onChange={e => update({webhook:e.target.value})}
          placeholder={saved.webhook ? '웹훅 등록됨 · 변경 시에만 입력' : 'Google Chat 수신 웹훅 URL'}/>
        <div className="oc-note">Workspace 스페이스 → 앱 및 통합 → <Help label="웹훅 추가" url="https://developers.google.com/workspace/chat/quickstart/webhooks"/></div>
      </>}
    </section>
    <section>
      {channelHeader('mail')}
      {draft.clearMail ? <div className="oc-warning">저장 시 Gmail 계정·앱 비밀번호 삭제 · 알림 및 Dot 발송 중지</div> : <>
        <div className="oc-fields">
          <input type="email" aria-label="Gmail 주소" autoComplete="off" value={draft.gmail}
            onChange={e => update({gmail:e.target.value})} placeholder="Gmail 주소"/>
          <input type="password" aria-label="Google 앱 비밀번호" autoComplete="new-password" value={draft.password}
            onChange={e => update({password:e.target.value})} placeholder={saved.password ? '앱 비밀번호 등록됨' : '앱 비밀번호 16자리'}/>
        </div>
        <div className="oc-note">본인에게 발송 · Google 2단계 인증 → <Help label="앱 비밀번호" url="https://myaccount.google.com/apppasswords"/></div>
      </>}
    </section>
    <section>
      <div className="oc-row">
        <strong><Bot size={16}/> ChatGPT Dot</strong>
        <Help label="Dotmail 설정" url="https://help.openai.com/en/articles/20001732-set-up-and-use-your-dots-email"/>
      </div>
      <input type="email" aria-label="Dotmail 주소" value={draft.dot} autoComplete="off"
        placeholder="name@dotmail.com" onChange={e => update({dot:e.target.value})}/>
      <div className="oc-note">Dot 프로필의 이메일 주소 · 발신 Gmail과 ChatGPT 계정 일치 필요</div>
    </section>
    {!!state.notices.length && <div className="oc-note">
      최근 알림 {state.notices.length}건　전송 {state.notices.filter(n => n.state === 'sent').length} · 대기 {state.notices.filter(n => n.state === 'pending').length} · 실패 {state.notices.filter(n => n.state === 'failed').length}
    </div>}
    <div className="oc-row">
      <span className="oc-note">{saved.dpapi?'앱 비밀번호·웹훅 · Windows DPAPI 보호':'인증 정보 · 허브 PC의 SQLite에 평문 저장'}</span>
      <button type="button" className="btn primary" disabled={!dirty} onClick={save}>
        <Check size={15}/>{busy === 'save' ? '저장 중…' : '설정 저장'}
      </button>
    </div>
  </fieldset>
}

export function Dot({state,notify,input,name,onSettings,refresh}: Pick<Props,'state'|'notify'> & {
  input:string, name:string, onSettings:()=>void,refresh:()=>Promise<unknown>
}) {
  const [text,setText] = useState('')
  const [include,setInclude] = useState(false)
  const [busy,setBusy] = useState(false)
  const {gmail,password,dot} = state.settings
  const ready = !!(gmail && password && dot)
  const body = text.trim() + (include && input ? `\n\n[ORCA 입력 · ${name}]\n${input}` : '')
  const tooLong = body.length > 100_000
  async function relay() {
    if(!text.trim()||busy||tooLong)return
    setBusy(true)
    try{
      await api('inbox/send',{message:body})
      setText('')
      setInclude(false)
      await refresh()
      notify('허브 명령함 전달 완료 · Dot 붙여넣기 대기')
    }catch(e){notify(message(e))}
    finally{setBusy(false)}
  }
  async function send() {
    if (!ready || !text.trim() || tooLong || busy) return
    setBusy(true)
    try {
      await api('dot',{message:body})
      setText('')
      setInclude(false)
      notify('Dot 명령 이메일 발송 완료')
    } catch(e) { notify(message(e)) }
    finally { setBusy(false) }
  }
  return <div className="oc-connect">
    <div className="oc-row">
      <strong><Bot size={18}/><span>{dot || 'Dotmail 미연결'}</span></strong>
      <button type="button" className="oc-text" onClick={onSettings} disabled={busy}>
        <Settings2 size={15}/>연결 설정
      </button>
    </div>
    <div className="oc-note">{ready ? 'Gmail 발신 · '+gmail : '직접 전달 · 명령 복사 → Dot 열기 → 붙여넣기. 자동 발송은 기존 Dotmail 지원 계정과 Gmail 앱 비밀번호 필요'}</div>
    <textarea placeholder="예) ORCA 입력의 전하와 다중도를 확인해 줘." aria-label="Dot 명령"
      value={text} rows={6} onChange={e => setText(e.target.value)} disabled={busy}/>
    <label className="oc-checkbox">
      <input type="checkbox" checked={include && !!input} onChange={e => setInclude(e.target.checked)}
        disabled={!input || busy}/>
      <span>현재 입력 본문 포함{input && name ? ' · '+name : ''}</span>
    </label>
    <div className="oc-row">
      <button type="button" className="btn" disabled={!text.trim()} onClick={()=>copy(body).then(()=>notify('명령 복사 완료')).catch(e=>notify(message(e)))}><Copy size={14}/>명령 복사</button>
      <Help url="https://chatgpt.com/dots" label="Dot 열기"/>
      {tooLong&&<span className="oc-warning">100,000자 초과</span>}
      <button type="button" className="btn primary" onClick={send} disabled={busy || !ready || tooLong || !text.trim()}>
        <Send size={14}/>{busy ? '전송 중…' : 'Dot에 이메일 전송'}
      </button>
    </div>
    <div className="oc-row">
      <button type="button" className="btn" onClick={relay} disabled={busy||tooLong||!text.trim()}>
        <Monitor size={14}/>허브 명령함에 전달
      </button>
    </div>
    <div className="oc-note">{state.hub}에만 저장 · 허브에서 명령 복사 → Dot에 직접 붙여넣기 · 자동 실행 없음</div>
    {state.local&&<HubInbox count={state.inbox||0} notify={notify} refresh={refresh}/>}
  </div>
}
