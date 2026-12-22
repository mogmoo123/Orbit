import { parseAtoms } from './chem.ts'

export const TRAJECTORY_LIMIT = 20_000_000
export type Trajectory = { text:string, starts:number[] }

// Index the file once without allocating a 3D model for every step.
export function indexTrajectory(text:string): Trajectory {
  if (text.length > TRAJECTORY_LIMIT) throw new Error('구조 경로 미리보기 제한 · 20 MB')
  const starts:number[] = []
  let cursor = 0, atomCount = 0
  function nextLine() {
    const end = text.indexOf('\n',cursor)
    cursor = end === -1 ? text.length : end+1
  }
  while (cursor < text.length) {
    const start = cursor
    nextLine()
    const header = text.slice(start,cursor).trim()
    if (!header) continue
    const count = Number(header)
    if (!/^\d+$/.test(header) || !Number.isSafeInteger(count) || !count || (atomCount && count !== atomCount)) {
      throw new Error((starts.length+1)+'단계 · XYZ 원자 수 확인 필요')
    }
    atomCount = count
    starts.push(start)
    for (let i=0; i<=count; i++) {
      if (cursor >= text.length) throw new Error(starts.length+'단계 · XYZ 좌표 누락')
      nextLine()
    }
  }
  if (!starts.length) throw new Error('구조 경로 없음')
  return { text, starts }
}

function energyFromComment(comment:string) {
  // ORCA writes "Coordinates from ORCA-job <name> E -154.833363354050".
  // Never infer a step's energy from its number or the full output energy list.
  const match = /(?:^|[\s,;])(?:E|Energy)\b[\s:=]+([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[DE][+-]?\d+)?)(?:\s*(?:Eh|Ha|Hartree|a\.u\.))?\s*(?=$|[,;])/i.exec(comment)
  const raw = match?.[1].replace(/[Dd]/,'E')
  return raw && Number.isFinite(Number(raw)) ? raw : null
}

export function frameAt({text,starts}:Trajectory, index:number) {
  if (starts[index] === undefined) throw new RangeError('구조 단계 범위 초과')
  const xyz = text.slice(starts[index],starts[index+1]).trim().replace(/\r\n/g,'\n')+'\n'
  const comment = xyz.split('\n',2)[1]
  return { xyz, atoms:parseAtoms(xyz), energy:energyFromComment(comment) }
}
