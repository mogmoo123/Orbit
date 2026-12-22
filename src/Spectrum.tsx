import {useEffect,useState,useMemo} from 'react'
import {AudioLines,Download,ChevronDown} from 'lucide-react'
import {api,exportText,message,type Detail} from './api'
import './spectrum.css'

const names={
  electronic:'전자 에너지',zpe:'영점 에너지 (ZPE)',thermal:'내부 에너지 (U)',
  enthalpy:'엔탈피 (H)',ts:'엔트로피 항 (TS)',gibbs:'깁스 자유 에너지 (G)',
}
type Thermo=Partial<Record<keyof typeof names|'temperature'|'pressure',number>>
type Peak=[number,number,number]
type Data={ir:Peak[];thermo:Thermo[];limited:boolean}
const fields=Object.keys(names) as (keyof typeof names)[]

function SpectrumPlot({ir}:{ir:Peak[]}){
  const [selected,setSelected]=useState(0)
  const peaks=useMemo(()=>ir.filter(v=>v[1]>0).sort((a,b)=>b[1]-a[1]),[ir])
  const {step,maxX,maxY,sticks}=useMemo(()=>{
    const step=Math.max(50,Math.ceil((peaks[0]?.[1]||0)/400)*100)
    const maxX=step*4
    const maxY=Math.max(...peaks.map(p=>p[2]),0)||1
    const sticks=peaks.map(p=>'M'+(600*(1-p[1]/maxX)).toFixed(2)+' 140v-'+(134*p[2]/maxY).toFixed(2)).join(' ')
    return {step,maxX,maxY,sticks}
  },[peaks])
  if(!peaks.length)return null
  const active=peaks[selected]||peaks[0]
  return <div className="irplot">
    <div className="spread"><strong>IR 스펙트럼</strong><small>{peaks.length}개 · cm⁻¹</small></div>
    <svg viewBox="0 0 600 144" preserveAspectRatio="none" aria-label="파수별 적외선 강도" onPointerMove={e=>{
      const rect=e.currentTarget.getBoundingClientRect()
      const point=maxX*(1-(e.clientX-rect.left)/rect.width)
      let index=0
      for(let i=1;i<peaks.length;i++){
        if(Math.abs(point-peaks[i][1])<Math.abs(point-peaks[index][1]))index=i
      }
      setSelected(index)
    }}>
      <path d="M0 6H600M0 73H600" stroke="var(--line)" strokeDasharray="3 4"/>
      <path d="M0 140H600" stroke="var(--muted)"/>
      <path d={sticks} stroke="var(--accent)" strokeWidth={2} vectorEffect="non-scaling-stroke"/>
      <path d={'M'+600*(1-active[1]/maxX)+' 140v-'+134*active[2]/maxY} stroke="var(--blue)" strokeWidth={3} vectorEffect="non-scaling-stroke"/>
    </svg>
    <div className="spread">{[4,3,2,1,0].map(a=><small key={a}>{a*step}</small>)}</div>
    <label className="spread">진동 모드
      <select aria-label="IR 진동 모드" value={selected} onChange={e=>setSelected(Number(e.target.value))}>
        {peaks.map(([mode,freq],i)=><option key={i} value={i}>{mode} · {freq} cm⁻¹</option>)}
      </select>
    </label>
    <div className="spread"><small>IR 강도</small><b className="mono">{active[2]} km/mol</b></div>
  </div>
}

export default function Spectrum({job}:{job:Detail}){
  const [data,setData]=useState<Data>()
  const [error,setError]=useState('')
  const [index,setIndex]=useState(0)
  const [retry,setRetry]=useState(0)
  const available=job.files.includes('output')&&!!job.result.frequencies?.length
  useEffect(()=>{
    if(!available)return
    let current=true
    setError('')
    api<Data>('spectrum/'+job.id).then(response=>{if(current)setData(response)}).catch(e=>{if(current)setError(message(e))})
    return ()=>{current=false}
  },[job.id,available,retry])
  if(!available)return null
  if(error)return <div className="warning">{error} <button className="btn" onClick={()=>setRetry(n=>n+1)}>다시 불러오기</button></div>
  if(!data||(!data.ir.length&&!data.thermo.length))return null
  const block=data.thermo[index]
  const name=job.name.replace(/\.inp$/i,'')
  const imaginary=job.result.frequencies?.filter(n=>n<0).length
  function save(){
    if(!data)return
    const rows=['Temperature (K),Pressure (atm),'+fields.map(k=>k+' (Eh)').join(','),
      ...data.thermo.map(row=>[row.temperature,row.pressure,...fields.map(k=>row[k])].join(',')),
      '','Mode,Frequency (cm^-1),Intensity (km/mol)',...data.ir.map(row=>row.join(','))]
    exportText(rows.join('\r\n')+'\r\n',name+'_freq.csv')
  }
  return <details open className="card spectra">
    <summary><AudioLines size={17}/>IR · 열화학<ChevronDown size={15}/></summary>
    {!!imaginary&&<div className="warning">허수 진동수 {imaginary}개 · 정상 모드 확인 필요</div>}
    {data.limited&&<div className="info">마지막 출력 8 MiB · 열화학 최대 64구간</div>}
    <div className="spectrum-body">
      <SpectrumPlot ir={data.ir}/>
      {block&&<div className="thermo">
        <div className="spread"><strong>열화학 · Eh</strong>
          <select aria-label="온도와 압력" value={index} onChange={e=>setIndex(Number(e.target.value))}>
            {data.thermo.map((row,i)=><option key={i} value={i}>{row.temperature??'—'} K · {row.pressure??'—'} atm</option>)}
          </select>
        </div>
        {fields.map(key=>block[key]!=null&&<div className="spread thermo-row" key={key}><span>{names[key]}</span><b className="mono">{block[key]?.toFixed(8)}</b></div>)}
      </div>}
    </div>
    <div className="actions"><button className="btn" onClick={save}><Download size={14}/>IR · 열화학 CSV</button></div>
  </details>
}
