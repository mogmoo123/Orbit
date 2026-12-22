import { useEffect, useMemo, useRef, useState } from 'react'
import { CaseSensitive, Cuboid, Maximize, Minimize, RotateCcw, Ruler, X } from 'lucide-react'
import type { Atom } from './chem'
import { distance, panZoom, pickAtom, scaleBar } from './measure'
import './molecule.css'

type Point = { x: number, y: number, z: number }
type RGB = [number, number, number]
type Sphere = Atom & { r: number, color: RGB }

// Approximate connectivity only. Covalent radii in Å, Cordero et al., doi:10.1039/B801115J.
const radii: Record<string, number> = {
  H:.31, He:.28, Li:1.28, Be:.96, B:.84, C:.76, N:.71, O:.66, F:.57, Ne:.58,
  Na:1.66, Mg:1.41, Al:1.21, Si:1.11, P:1.07, S:1.05, Cl:1.02, Ar:1.06,
  K:2.03, Ca:1.76, Sc:1.7, Ti:1.6, V:1.53, Cr:1.39, Mn:1.39, Fe:1.32, Co:1.26, Ni:1.24,
  Cu:1.32, Zn:1.22, Ga:1.22, Ge:1.2, As:1.19, Se:1.2, Br:1.2, Kr:1.16,
  Rb:2.2, Sr:1.95, Y:1.9, Zr:1.75, Nb:1.64, Mo:1.54, Tc:1.47, Ru:1.46, Rh:1.42, Pd:1.39,
  Ag:1.45, Cd:1.44, In:1.42, Sn:1.39, Sb:1.39, Te:1.38, I:1.39, Xe:1.4, Cs:2.44, Ba:2.15,
  La:2.07, Hf:1.75, Ta:1.7, W:1.62, Re:1.51, Os:1.44, Ir:1.41, Pt:1.36, Au:1.36, Hg:1.32,
}
const palette: Record<string, RGB> = {
  H:[225,235,246], C:[90,106,133], N:[57,119,243], O:[251,67,78], F:[120,228,151],
  Cl:[71,205,96], Br:[176,68,49], I:[170,77,212], P:[255,143,48], S:[253,205,42],
  B:[243,154,172], Si:[216,174,121], Na:[165,118,236], Mg:[140,222,93], Fe:[213,100,50],
  Cu:[196,126,75], Au:[250,197,60], Zn:[141,153,175], Li:[178,122,249], K:[140,83,209],
}

function bondsFor(atoms: Atom[]) {
  // Avoid quadratic work on collapsed coordinates. In dense scenes retain
  // every atom centre for measurement, omitting inferred bonds as a group.
  if (atoms.length > 5000) return null
  const radiiByAtom = atoms.map(a => radii[a.symbol] ?? 1.5)
  const side = radiiByAtom.reduce((max, r) => Math.max(max, r), 0) * 2.4 + .04
  const bins = new Map<string, number[]>()
  const bonds: [number, number][] = []
  let comparisons = 0
  for (let i=0; i<atoms.length; i++) {
    const a = atoms[i]
    const [x, y, z] = [a.x, a.y, a.z].map(v => Math.floor(v / side))
    for (let dx = -1; dx <= 1; dx++) for (let dy = -1; dy <= 1; dy++) for (let dz = -1; dz <= 1; dz++) {
      const nearby = bins.get([x+dx, y+dy, z+dz].join())
      if (!nearby) continue
      for (const j of nearby) {
        if (++comparisons > 150*atoms.length) return null
        const b = atoms[j]
        const d = Math.hypot(a.x-b.x, a.y-b.y, a.z-b.z)
        if (d > .25 && d < (radiiByAtom[i]+radiiByAtom[j])*1.2 + .04) {
          if (bonds.length >= Math.min(5000,6*atoms.length+32)) return null
          bonds.push([i,j])
        }
      }
    }
    const cell = [x,y,z].join()
    if (!bins.has(cell)) bins.set(cell, [])
    bins.get(cell)!.push(i)
  }
  return bonds
}

const axes = [{x:1,y:0,z:0}, {x:0,y:1,z:0}, {x:0,y:0,z:1}]
function turn(vectors: Point[], yaw: number, pitch: number, roll = 0) {
  const [cy, cp, cr] = [yaw,pitch,roll].map(Math.cos)
  const [sy, sp, sr] = [yaw,pitch,roll].map(Math.sin)
  return vectors.map(({x,y,z}) => {
    const x1 = cy*x + sy*z, z1 = cy*z - sy*x
    const y1 = cp*y - sp*z1
    return { x: cr*x1 - sr*y1, y: sr*x1 + cr*y1, z: sp*y + cp*z1 }
  })
}
function rotate({x,y,z}: Point, [a,b,c]: Point[]) {
  return { x:x*a.x+y*b.x+z*c.x, y:x*a.y+y*b.y+z*c.y, z:x*a.z+y*b.z+z*c.z }
}
function initialOrientation(atoms: Atom[], bonds: [number,number][]) {
  if (atoms.length > 96 && !bonds.length) return turn(axes,-.78,-.24,-.38)
  // Avoid edge-on views. For larger inputs, score just the bonded pairs.
  const pairs = atoms.length > 96 ? bonds : atoms.flatMap((_,i) =>
    Array.from({length:i}, (_,j) => [i,j]))
  const candidates = [[-.78,-.24,-.38], [.56,.27,.15], [.21,-.19,0], [0,0,0], [0,1.4,0], [1.4,0,0]]
  let orientation = axes, best = Infinity
  for (const [yaw,pitch,roll] of candidates) {
    const basis = turn(axes, yaw, pitch, roll)
    const points = atoms.map(a => rotate(a, basis))
    let penalty = 0
    for (const [i,j] of pairs) {
      const a = points[i], b = points[j]
      const length = Math.hypot(a.x-b.x, a.y-b.y)
      penalty += Math.max(0, .84 - length) ** 2
    }
    if (penalty < best) { orientation = basis; best = penalty }
    if (best < .001) break
  }
  return orientation
}

function modelFor(atoms: Atom[], reference?: {orientation:Point[], width:number, height:number}) {
  const valid = atoms.every(a => [a.x,a.y,a.z].every(n => Math.abs(n) <= Number.MAX_SAFE_INTEGER))
  if (!valid) atoms = []
  const estimated = bondsFor(atoms)
  const bonds = estimated ?? []
  const orientation = reference?.orientation ?? initialOrientation(atoms, bonds)
  let left = Infinity, right = -Infinity, bottom = Infinity, top = -Infinity, back = Infinity, front = -Infinity
  const spheres: Sphere[] = atoms.map(a => {
    const {x,y,z} = rotate(a, orientation)
    const r = a.symbol === 'H' ? .257 : .31 + .14 * Math.min(1.45, radii[a.symbol] ?? 1.25)
    left = Math.min(left,x-r); right = Math.max(right,x+r)
    bottom = Math.min(bottom,y-r); top = Math.max(top,y+r)
    back = Math.min(back,z-r); front = Math.max(front,z+r)
    return { x,y,z,r, symbol:a.symbol, color:palette[a.symbol] ?? [73,196,183] }
  })
  for (const p of spheres) {
    p.x -= (left+right)/2
    p.y -= (bottom+top)/2
    p.z -= (back+front)/2
  }
  // Keep the trajectory camera stable. Only zoom out for large structural changes.
  const width = reference ? Math.max(reference.width, .9*(right-left)) : right-left
  const height = reference ? Math.max(reference.height, .9*(top-bottom)) : top-bottom
  return { spheres, bonds, orientation, width, height, valid, simplified:estimated === null }
}

const initial = { basis:axes, zoom:1, x:0, y:0 }
type View = typeof initial
type Frame = { image: ImageData, depth: Float32Array }
type Model = ReturnType<typeof modelFor>
type Gesture = { x:number, y:number, moved:boolean }

function pixelsPerAngstrom(w:number, h:number, model:Model, view:View) {
  return Math.min(.81*w/model.width, .76*h/model.height, .64*Math.min(w,h)) * view.zoom
}

// Orthographic sphere/cylinder intersections. A shared z-buffer keeps bonds
// clipped to the atom surfaces even when a bond points straight at the viewer.
function render(frame: Frame, model: Model, view: View) {
  const { image:{width:w, height:h, data}, depth } = frame
  const scale = pixelsPerAngstrom(w,h,model,view)
  const maxRadius = model.simplified ? Math.sqrt(2400000/model.spheres.length) : Infinity
  const detailed = model.bonds.length > 0 && model.spheres.length <= 1000
  const points = model.spheres.map(a => {
    const {x,y,z} = rotate(a, view.basis)
    return {symbol:a.symbol, color:a.color, x:w*(.5+view.x)+x*scale, y:h*(.47+view.y)-y*scale,
      z:z*scale, r:Math.max(.8,Math.min(maxRadius,a.r*scale)), neighbors:detailed ? [] as Point[] : null}
  })
  // Nearby bond directions give a soft contact shadow on each sphere.
  if (detailed) for (const [i,j] of model.bonds) {
    const a = points[i], b = points[j]
    const dx = b.x-a.x, dy = b.y-a.y, dz = b.z-a.z
    const d = Math.hypot(dx,dy,dz)
    a.neighbors!.push({x:dx/d, y:dy/d, z:dz/d})
    b.neighbors!.push({x:-dx/d, y:-dy/d, z:-dz/d})
  }
  data.fill(0)
  depth.fill(-Infinity)
  function shade(i: number, z: number, x: number, y: number, n: number, color: RGB, ambient = 1) {
    if (depth[i] >= z) return
    depth[i] = z
    const light = Math.max(0, -.44*x - .66*y + .61*n)
    const diffuse = (.29 + .59*light + .30*n - .06*y) * ambient
    const halfway = Math.max(0, -.245*x - .368*y + .897*n)
    const h2 = halfway*halfway, h4 = h2*h2, h8 = h4*h4
    const broad = h8*h8, h32 = broad*broad, h64 = h32*h32
    const specular = (45*broad + 128*h64*h64) * ambient * (color[1] > 215 ? .35 : 1)
    const edge = (1-n) ** 2 * (50 + 30*x - 12*y)
    const offset = 4*i
    data[offset]   = color[0]*diffuse + specular + edge*.64
    data[offset+1] = color[1]*diffuse + specular + edge*.82
    data[offset+2] = color[2]*diffuse + specular + edge
    data[offset+3] = 255
  }
  const r = .102*scale
  for (const a of points) {
    if (a.x+a.r < 0 || a.y+a.r < 0 || a.x-a.r >= w || a.y-a.r >= h) continue
    const right = Math.min(w, a.x+a.r), bottom = Math.min(h, a.y+a.r)
    const cutoff = a.neighbors ? Math.sqrt(1-(r/a.r)**2) - .22 : 0
    for (let y=Math.max(0,Math.ceil(a.y-a.r)); y<bottom; y++) {
      const ny = (y-a.y)/a.r
      for (let x=Math.max(0,Math.ceil(a.x-a.r)); x<right; x++) {
        const nx = (x-a.x)/a.r, nz2 = 1-nx*nx-ny*ny
        if (nz2 <= 0) continue
        const nz = Math.sqrt(nz2)
        const pixel = y*w+x, z = a.z+nz*a.r
        if (depth[pixel] >= z) continue
        let contact = 0
        if (a.neighbors) for (const b of a.neighbors) contact = Math.max(contact, nx*b.x+ny*b.y+nz*b.z-cutoff)
        shade(pixel, z, nx, ny, nz, a.color, 1-6*contact*contact)
      }
    }
  }
  const rod: RGB = [167,181,204]
  for (const [i,j] of model.bonds) {
    const a = points[i], b = points[j]
    const dx = b.x-a.x, dy = b.y-a.y, dz = b.z-a.z
    const span = Math.hypot(dx,dy), length = Math.hypot(span,dz)
    if (span < .01) continue
    const u = dx/span, v = dy/span, tilt = dz/length, side = span/length
    const left = Math.max(0,Math.ceil(Math.min(a.x,b.x)-r)), right = Math.min(w,Math.max(a.x,b.x)+r)
    const top = Math.max(0,Math.ceil(Math.min(a.y,b.y)-r)), bottom = Math.min(h,Math.max(a.y,b.y)+r)
    for (let y=top; y<bottom; y++) for (let x=left; x<right; x++) {
      const across = ((y-a.y)*u - (x-a.x)*v)/r
      if (Math.abs(across) >= 1) continue
      const face = Math.sqrt(1-across*across)
      const along = ((x-a.x)*u + (y-a.y)*v + tilt*r*face)/side
      if (along < 0 || along > length) continue
      const contact = Math.min(along-a.r, length-along-b.r)
      const ambient = .59 + .41*Math.min(1,Math.max(0,contact/(1.55*r)))
      shade(y*w+x, a.z+along*tilt+side*r*face, -v*across-u*tilt*face, u*across-v*tilt*face,
        side*face, rod, ambient)
    }
  }
  return points
}

const help = '원자 2개 선택 시 거리 측정 · 드래그 회전 · Shift + 드래그 또는 두 손가락 이동 · 휠 또는 핀치 확대/축소 · 결합선은 원자 간 거리로 추정'

function highlight(ctx:CanvasRenderingContext2D, points:ReturnType<typeof render>, pair:number[], ratio:number, dark:boolean) {
  const [a,b] = pair.map(i => points[i])
  if (!a) return
  ctx.save()
  ctx.strokeStyle = dark ? '#5de0b8' : '#007966'
  ctx.lineWidth = 2*ratio
  ctx.shadowColor = dark ? '#031517' : '#fff'
  ctx.shadowBlur = 3*ratio
  if (b) {
    ctx.setLineDash([4*ratio,3*ratio])
    ctx.beginPath()
    ctx.moveTo(a.x,a.y)
    ctx.lineTo(b.x,b.y)
    ctx.stroke()
    ctx.setLineDash([])
  }
  for (const p of b ? [a,b] : [a]) {
    ctx.beginPath()
    ctx.arc(p.x,p.y,p.r+3*ratio,0,Math.PI*2)
    ctx.stroke()
  }
  ctx.restore()
}

export default function Molecule({atoms,dark,referenceAtoms}: {atoms: Atom[], dark: boolean, referenceAtoms?: Atom[]}) {
  const root = useRef<HTMLDivElement>(null)
  const canvas = useRef<HTMLCanvasElement>(null)
  const frame = useRef<Frame | null>(null)
  const projected = useRef<ReturnType<typeof render>>([])
  const pointers = useRef(new Map<number,Gesture>())
  const reference = useMemo(() => referenceAtoms?.length ? modelFor(referenceAtoms) : undefined, [referenceAtoms])
  const model = useMemo(() => modelFor(atoms,reference), [atoms,reference])
  const [view, setView] = useState(initial)
  const [labels, setLabels] = useState(false)
  const [expanded, setExpanded] = useState(false)
  const [fallback, setFallback] = useState(false)
  const [failed, setFailed] = useState(false)
  const [pair, setPair] = useState<number[]|null>(null)
  const [size, setSize] = useState({w:0, h:0})
  const symbols = useMemo(() => atoms.map(a => a.symbol).join(), [atoms])
  const measure = pair?.every(i => atoms[i]) ? pair : null
  const scale = scaleBar(pixelsPerAngstrom(size.w,size.h,model,view),Math.max(30, Math.min(64,size.w-235)))
  const hasModel = model.spheres.length > 0 && !failed
  const atomName = (index:number) => atoms[index].symbol+'['+index+']'

  useEffect(() => { setView(initial); setPair(null); pointers.current.clear() }, [symbols])
  useEffect(() => {
    const element = canvas.current!
    const observer = new ResizeObserver(() => setSize({w:element.clientWidth, h:element.clientHeight}))
    observer.observe(element)
    const sync = () => setExpanded(document.fullscreenElement === root.current)
    const wheel = (event: WheelEvent) => {
      if (!element.clientWidth || !hasModel) return
      event.preventDefault()
      const factor = Math.exp(-event.deltaY*(event.deltaMode ? .04 : .0015))
      const box = element.getBoundingClientRect()
      setView(v => panZoom(v,0,0,factor,(event.clientX-box.left)/box.width-.5,(event.clientY-box.top)/box.height-.47))
    }
    document.addEventListener('fullscreenchange', sync)
    element.addEventListener('wheel', wheel, {passive:false})
    return () => {
      observer.disconnect()
      document.removeEventListener('fullscreenchange', sync)
      element.removeEventListener('wheel', wheel)
    }
  }, [hasModel])

  useEffect(() => {
    const {w,h} = size
    const element = canvas.current!
    const ctx = element.getContext('2d')
    projected.current = []
    if (!ctx) { setFailed(true); return }
    if (!w || !h) return
    if (!model.spheres.length) {
      ctx.clearRect(0,0,element.width,element.height)
      frame.current = null
      return
    }
    const large = model.simplified || model.spheres.length > 500
    const ratio = large ? Math.min(1.4, Math.sqrt(600000/(w*h))) : Math.min(2.25, Math.sqrt(2400000/(w*h)))
    const width = Math.ceil(w*ratio), height = Math.ceil(h*ratio)
    if (!frame.current || element.width !== width || element.height !== height) {
      element.width = width
      element.height = height
      frame.current = null
      try {
        frame.current = { image:ctx.createImageData(width,height), depth:new Float32Array(width*height) }
      } catch { setFailed(true); return }
    }
    const points = render(frame.current, model, view)
    projected.current = points
    ctx.putImageData(frame.current.image, 0, 0)
    setFailed(false)
    if (labels) {
      ctx.textAlign = 'center'
      ctx.textBaseline = 'middle'
      ctx.font = `bold ${Math.round(12*ratio)}px system-ui`
      for (const p of points) {
        if (p.r < 7*ratio || p.x<0 || p.x>=width || p.y<0 || p.y>=height) continue
        const i = Math.round(p.y)*width + Math.round(p.x)
        if (frame.current.depth[i] > p.z+p.r+.01) continue
        ctx.fillStyle = ['H','S','F','Mg','Cl'].includes(p.symbol) ? '#193040' : '#ffffff'
        ctx.fillText(p.symbol, p.x, p.y)
      }
    }
    if (measure?.length) highlight(ctx,points,measure,ratio,dark)
  }, [model,view,size,labels,measure,dark])

  function drag(dx: number, dy: number, pan: boolean, zoom = 1) {
    if (!size.w || !size.h) return
    setView(v => pan
      ? panZoom(v,dx/size.w,dy/size.h,zoom)
      : {...v, basis:turn(v.basis,dx*.011,dy*.011)})
  }
  function selectAtom(e:React.PointerEvent<HTMLCanvasElement>) {
    if (atoms.length < 2) return
    const el = e.currentTarget, box = el.getBoundingClientRect()
    const sx = el.width/box.width, sy = el.height/box.height
    const index = pickAtom(projected.current,(e.clientX-box.left)*sx,(e.clientY-box.top)*sy,
      (e.pointerType === 'touch' ? 10 : 4)*sx)
    setPair(prev => index<0 || prev?.includes(index) ? null : prev?.length === 1 ? [prev[0],index] : [index])
  }
  async function fullScreen() {
    if (fallback) { setFallback(false); return }
    if (expanded) { await document.exitFullscreen(); return }
    if (!document.fullscreenEnabled) { setFallback(true); return }
    try { await root.current?.requestFullscreen() } catch { setFallback(true) }
  }
  const fullLabel = expanded || fallback ? '전체 화면 종료' : '전체 화면'
  return <div ref={root} className={`mol-view ${dark ? 'mol-dark' : 'mol-light'}${fallback ? ' mol-expanded' : ''}`}
    onKeyDown={e => {if (e.key === 'Escape') {setPair(null); setFallback(false)}}}>
    <canvas ref={canvas} title={help} tabIndex={hasModel ? 0 : -1} aria-label={`분자 구조 · ${help}`}
      onDoubleClick={() => { if (!measure) setView(initial) }}
      onContextMenu={e => e.preventDefault()}
      onPointerDown={e => {
        if (pointers.current.size >= 2) return
        e.currentTarget.setPointerCapture(e.pointerId)
        const multi = pointers.current.size > 0
        if (multi) pointers.current.forEach(p => { p.moved = true })
        pointers.current.set(e.pointerId, {x:e.clientX, y:e.clientY, moved:multi})
      }}
      onPointerCancel={e => pointers.current.delete(e.pointerId)}
      onPointerUp={e => {
        const gesture = pointers.current.get(e.pointerId)
        pointers.current.delete(e.pointerId)
        if (gesture && !gesture.moved && e.button === 0 && !e.shiftKey) selectAtom(e)
      }}
      onLostPointerCapture={e => pointers.current.delete(e.pointerId)}
      onPointerMove={e => {
        const start = pointers.current.get(e.pointerId)
        if (!start) return
        const x = e.clientX, y = e.clientY
        if (!start.moved && Math.hypot(x-start.x,y-start.y) < (e.pointerType === 'touch' ? 7 : 3)) return
        const other = Array.from(pointers.current.values()).find(p => p !== start)
        if (other) {
          const previous = Math.hypot(start.x-other.x,start.y-other.y)
          const factor = Math.hypot(x-other.x,y-other.y)/Math.max(1,previous)
          const box = e.currentTarget.getBoundingClientRect()
          const cx = ((other.x+start.x)/2-box.left)/box.width-.5
          const cy = ((other.y+start.y)/2-box.top)/box.height-.47
          setView(v => panZoom(v,(x-start.x)/(2*box.width),(y-start.y)/(2*box.height),factor,cx,cy))
        } else drag(x-start.x,y-start.y,e.shiftKey || e.buttons !== 1)
        pointers.current.set(e.pointerId, {x,y,moved:true})
      }}
      onKeyDown={e => {
        const motions: Record<string, number[]> = {ArrowLeft:[-14,0], ArrowRight:[14,0], ArrowDown:[0,14], ArrowUp:[0,-14]}
        const delta = motions[e.key]
        if (delta) drag(delta[0],delta[1],e.shiftKey)
        else if (['+','=','-'].includes(e.key)) drag(0,0,true,e.key === '-' ? .85 : 1.18)
        else if (e.key === 'Home') setView(initial)
        else return
        e.preventDefault()
      }}
    />
    {!hasModel ? <div className="mol-empty"><Cuboid size={30} strokeWidth={1.3} />
      {failed ? '캔버스 초기화 실패' : !model.valid ? 'XYZ 좌표 범위 초과' : 'XYZ 좌표 없음'}
    </div> : <>
      {measure ? <div className="mol-measure">
        <span role="status" title="ORCA 원자 번호 · 0부터 시작">
          {!measure.length ? '거리 측정 · 원자 2개 선택' : measure.length === 1 ? atomName(measure[0])+' · 두 번째 원자 선택' :
            <>{atomName(measure[0])} – {atomName(measure[1])}
              <b>{distance(atoms[measure[0]],atoms[measure[1]]).toFixed(4)} Å</b></>}
        </span>
        <button type="button" aria-label="거리 측정 해제" title="거리 측정 해제" onClick={() => setPair(null)}><X size={14}/></button>
      </div> : model.simplified && <div className="mol-measure">대형·밀집 구조 · 결합선 생략</div>}
      {scale && <div className="mol-scale" title="화면 평면의 길이">
        {scale.angstrom} Å<i style={{width:scale.width}}/>
      </div>}
      <svg className="mol-axes" aria-hidden="true" viewBox="-30 -30 60 60">
        {model.orientation.map((v,i) => {
          const {x,y} = rotate(v,view.basis)
          const color = (dark ? ['#f47780','#46c999','#6b9ffb'] : ['#c94b52','#008161','#396ec4'])[i]
          if (Math.hypot(x,y) < .35) return null
          return <g key={i} fill={color}>
            <line stroke={color} x2={x*18} y2={-y*18} strokeWidth={1.5} />
            <text x={x*24} y={-y*24+3} textAnchor="middle">{'XYZ'[i]}</text>
          </g>
        })}
        <circle r={2.3} fill="currentColor" />
      </svg>
      <div className="mol-tools">
        <button type="button" title="원자 간 거리 측정 · Å" aria-label="원자 간 거리 측정" aria-pressed={!!measure}
          disabled={atoms.length<2} onClick={() => setPair(measure ? null : [])}><Ruler size={16}/></button>
        <button type="button" title="원소 기호" aria-label="원소 기호" aria-pressed={labels}
          onClick={() => setLabels(!labels)}><CaseSensitive size={18} /></button>
        <button type="button" title="보기 초기화" aria-label="보기 초기화"
          onClick={() => setView(initial)}><RotateCcw size={15} /></button>
        <button type="button" title={fullLabel} aria-label={fullLabel} onClick={fullScreen}>
          {expanded || fallback ? <Minimize size={15} /> : <Maximize size={15} />}
        </button>
      </div>
    </>}
    {!hasModel && (expanded || fallback) && <div className="mol-tools">
      <button type="button" title={fullLabel} aria-label={fullLabel} onClick={fullScreen}><Minimize size={15}/></button>
    </div>}
  </div>
}
