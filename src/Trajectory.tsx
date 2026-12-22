import { useEffect, useMemo, useRef, useState } from 'react'
import { ArrowRight, Box, ChevronLeft, ChevronRight, Copy, Pause, Play, Route } from 'lucide-react'
import { fileText, copy, message, type Detail } from './api'
import { parseAtoms } from './chem'
import Molecule from './Molecule'
import { frameAt, indexTrajectory, TRAJECTORY_LIMIT, type Trajectory } from './trajectoryFrames'
import './trajectory.css'

type Props = { job:Detail, dark:boolean, notify:(s:string)=>void, useXYZ:(s:string)=>void }

export function Structure(props:Props) {
  return <StructureCard key={props.job.id} {...props}/>
}

function StructureCard({job,dark,notify,useXYZ}:Props) {
  const [file,setFile] = useState<Trajectory>()
  const [open,setOpen] = useState(false)
  const [loading,setLoading] = useState(false)
  const [error,setError] = useState('')
  const [step,setStep] = useState(0)
  const [playing,setPlaying] = useState(false)
  const mounted = useRef(true)
  const source = job.result.xyz || job.input
  const standard = useMemo(() => parseAtoms(source), [source])
  const first = useMemo(() => file && frameAt(file,0), [file])
  const frame = useMemo(() => open && file ? (step ? frameAt(file,step) : first) : undefined, [file,step,open,first])
  const atoms = frame?.atoms ?? standard
  const count = file?.starts.length ?? 0
  const baseLabel = job.result.xyz ? '최종 구조' : '입력 구조'
  const stepLabel = (step+1)+' / '+count

  useEffect(() => {
    mounted.current = true
    return () => { mounted.current = false }
  }, [])
  useEffect(() => {
    if (!playing) return
    if (!frame?.atoms.length || step >= count-1) {
      setPlaying(false)
      return
    }
    const timer = setTimeout(() => setStep(step+1), 450)
    return () => clearTimeout(timer)
  }, [playing,step,count,frame])

  async function toggle() {
    setPlaying(false)
    if (file) { setOpen(!open); return }
    setError('')
    setLoading(true)
    try {
      const text = await fileText('files/'+job.id+'/trajectory', TRAJECTORY_LIMIT)
      if (!mounted.current) return
      setFile(indexTrajectory(text))
      setOpen(true)
    } catch (e) {
      if (mounted.current) setError(message(e))
    } finally {
      if (mounted.current) setLoading(false)
    }
  }
  function seek(index:number) {
    setPlaying(false)
    setStep(index)
  }
  function play() {
    if (step === count-1) setStep(0)
    setPlaying(!playing)
  }
  function copyFrame(xyz:string) {
    setPlaying(false)
    copy(xyz).then(() => notify((step+1)+'단계 XYZ 복사 완료')).catch(e => notify(message(e)))
  }

  return <div className="card trj-card">
    <div className="bar">
      <strong><Box size={16}/>{frame ? '최적화 경로' : baseLabel}<small>{atoms.length} atoms</small></strong>
      {job.files.includes('trajectory') && <button type="button" className="btn trj-toggle" aria-expanded={open}
        title={open ? baseLabel+' 보기' : '_trj.xyz 불러오기 · 최대 20 MB'} disabled={loading} onClick={toggle}>
        <Route size={14}/>{loading ? '불러오는 중…' : open ? baseLabel : '최적화 경로'}
      </button>}
    </div>
    <div className="model">
      <Molecule atoms={atoms} dark={dark} referenceAtoms={frame ? first?.atoms : undefined}/>
    </div>
    {error && <div className="trj-error" role="alert">{error} · 계산 파일에서 _trj.xyz 다운로드 가능</div>}
    {frame && <div className="trj-controls">
      <div className="trj-player">
        <button type="button" className="icon" aria-label="이전 단계" title="이전 단계" disabled={!step} onClick={() => seek(step-1)}>
          <ChevronLeft size={17}/>
        </button>
        <button type="button" className="icon trj-play" title={playing ? '일시 정지' : '경로 재생'}
          aria-label={playing ? '일시 정지' : '경로 재생'} disabled={count < 2 || !atoms.length} onClick={play}>
          {playing ? <Pause size={14} fill="currentColor"/> : <Play size={14} fill="currentColor"/>}
        </button>
        <button type="button" className="icon" aria-label="다음 단계" title="다음 단계" disabled={step === count-1} onClick={() => seek(step+1)}>
          <ChevronRight size={17}/>
        </button>
        <input type="range" aria-label="최적화 단계" aria-valuetext={stepLabel} min={1} max={count} value={step+1}
          disabled={count < 2} onChange={e => seek(Number(e.currentTarget.value)-1)}/>
        <small>{stepLabel}</small>
      </div>
      {atoms.length ? <div className="trj-options">
        {frame.energy && <span className="mono" title="XYZ 주석의 단계별 에너지">{frame.energy} Eh</span>}
        <div className="group">
          <button type="button" className="btn" onClick={() => copyFrame(frame.xyz)}><Copy size={13}/>단계 XYZ 복사</button>
          <button type="button" className="btn" onClick={() => {setPlaying(false); useXYZ(frame.xyz)}}>편집기에 적용<ArrowRight size={13}/></button>
        </div>
      </div> : <div className="trj-error" role="alert">{step+1}단계 · XYZ 좌표 형식 확인 필요</div>}
    </div>}
  </div>
}
