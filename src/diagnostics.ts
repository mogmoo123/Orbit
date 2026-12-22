import { coordinateScale, elements, parseAtomRow } from './chem.ts'

export type Diagnostic = { line: number; level: 'error' | 'warning'; message: string }
type SourceLine = { line: number; text: string }
type Report = (line: number, message: string, level?: Diagnostic['level']) => void

const atomicNumbers = new Map(elements.map((symbol, index) => [symbol.toLowerCase(), index + 1]))
const positive = (s: string) => /^\d{1,9}$/.test(s) && Number(s) > 0
const blockNames = new Set((
  'pal scf geom method basis coords output freq tddft cis cpcm elprop eprnmr rel mp2 mdci casscf ' +
  'mrci plots neb irc md goat'
).split(' '))

function checkXYZ(header: SourceLine, rows: SourceLine[], skipSpin: boolean, report: Report) {
  const [q, m, ...rest] = header.text.replace(/^\*\s*xyz\b/i, '').trim().split(/\s+/)
  const charge = Number(q), multiplicity = Number(m)
  const valid = /^[+-]?\d+$/.test(q) && Number.isSafeInteger(charge) && positive(m) && !rest.length
  if (!valid) report(header.line, '* xyz 형식 · 정수 전하와 양의 정수 다중도 필요 (예: * xyz 0 1)')
  if (!rows.length) {
    if (valid) report(header.line, '빈 XYZ 블록 · 원소 기호와 X Y Z 좌표 필요')
    return
  }
  if (/^\d+$/.test(rows[0].text)) {
    report(rows[0].line, 'XYZ 파일의 원자 수·주석 행 제거 필요')
    return
  }

  // Only infer electron count for literal, unmodified atoms. ORCA also supports
  // fragments, ghost/dummy atoms, point charges, custom bases and parameters.
  let known = valid && !skipSpin
  let inBasis = false
  let electrons = -charge
  const positions = new Map<string, number>()
  for (const { line, text } of rows) {
    if (inBasis || /\bnew\w+/i.test(text)) {
      inBasis = !/\bend\b/i.test(text)
      known = false
      continue
    }
    if (/^(?:da|x|xx|q|d|t|end)\b/i.test(text)) {
      known = false
      continue
    }
    const label = text.split(/\s+/, 1)[0]
    const bare = label.replace(/(?:\(\d+\)|[:>]|\d+)$/, '')
    const z = atomicNumbers.get(bare.toLowerCase())
    if (!z) {
      report(line, '원소 기호 확인 필요 · ' + label.slice(0, 16))
      known = false
      continue
    }
    if (bare !== label || /[:>{}()]|\b[zm]\s*=/i.test(text)) {
      known = false
      continue
    }
    const atom = parseAtomRow(text)
    if (!atom) {
      report(line, '좌표 형식 · 원소 기호 뒤 숫자 3개 (X Y Z)')
      known = false
      continue
    }
    electrons += z
    const point = [atom.x, atom.y, atom.z].join(',')
    const first = positions.get(point)
    if (first) report(line, first + '행과 원자 좌표 중복 · 원자 간 거리 0', 'warning')
    else positions.set(point, line)
  }
  if (!known) return
  if (electrons < 0) report(header.line, '전자 수 음수 · 총전하 확인 필요')
  else if (multiplicity > electrons + 1) report(header.line, '전자 ' + electrons + '개 · 최대 다중도 ' + (electrons + 1))
  else if ((electrons + multiplicity) % 2 === 0) {
    report(header.line, '전자 ' + electrons + '개 · ' + (electrons % 2 === 0 ? '홀수' : '짝수') + ' 다중도 필요 · 전하 확인')
  }
}

/** Lightweight preflight, restricted to forms whose meaning can be inferred locally. */
export function diagnostics(input: string): Diagnostic[] {
  const issues: Diagnostic[] = []
  const report: Report = (line, message, level = 'error') => { issues.push({ line, level, message }) }
  const lines = input.split(/\r\n?|\n/).map((raw, i) => ({
    line: i + 1,
    text: raw.replace(/"[^"]*"|#[^#]*#?/g, s => s.startsWith('#') ? ' ' : '""').trim(),
  })).filter(row => row.text)
  if (!lines.length) return [{ line: 1, level: 'error', message: 'ORCA 입력 없음' }]

  let hasCoordinates = false
  let palLine = 0, memoryLine = 0
  if (coordinateScale(input) == null) {
    report(lines.find(row => /^!.*\b(?:bohrs|angs)\b/i.test(row.text))?.line ?? 1, '좌표 단위 중복 · Angs 또는 Bohrs 하나만 지정')
  }
  const skipSpin = lines.some(({ text }) => /\b(?:ghost\w*|qmmm\w*|fragment\w*|brokenSym\w*)\b|^%\s*(?:frag|coords)\b/i.test(text))
  function parallel(line: number) {
    if (palLine) report(line, 'PAL 중복 · ' + palLine + '행과 현재 설정 중 하나만 사용')
    else palLine = line
  }

  for (let i = 0; i < lines.length; i++) {
    const head = lines[i]
    const { line, text } = head
    if (text.startsWith('!')) {
      if (/%\s*\w/.test(text)) report(line, '% 블록 · ! 키워드와 별도 행에 입력')
      else if (/\bmaxcore\b/i.test(text)) report(line, '메모리 지정 · 별도 행에 %maxcore 2000')
      else if (/\bnprocs(?:_world)?\b/i.test(text)) report(line, '프로세스 수 지정 · 별도 행에 %pal nprocs 4 end')
      for (const match of text.matchAll(/\bpal(\d+)\b/gi)) {
        parallel(line)
        if (!positive(match[1]) || Number(match[1]) < 2) report(line, 'PAL 병렬 프로세스 수 · 2 이상 필요')
        else if (!/^(?:[2-8]|16|32|64)$/.test(match[1]) && !text.includes(match[0] + '(')) {
          report(line, '병렬 프로세스 수 직접 지정 · %pal nprocs ' + match[1] + ' end 권장', 'warning')
        }
      }
      continue
    }
    if (text.startsWith('*')) {
      if (text === '*') {
        report(line, '시작 행 없는 좌표 종료 기호 *')
        continue
      }
      if (hasCoordinates) report(line, '좌표 블록 중복 · 단일 구조 확인 필요', 'warning')
      hasCoordinates = true
      if (/^\*\s*(?:xyzfile|xyzname|intfile|pdbfile|ctfile|gzmtfile)\b/i.test(text)) {
        report(line, '외부 좌표 파일 참조 · 워커 전송 전 XYZ 좌표 붙여넣기 필요')
        continue
      }
      const start = i + 1
      while (i + 1 < lines.length && !/^[!%*]/.test(lines[i + 1].text)) i++
      const closed = lines[i + 1]?.text === '*'
      if (/^\*\s*xyz\b/i.test(text)) {
        if (closed || i >= start) checkXYZ(head, lines.slice(start, i + 1), skipSpin || !closed, report)
      } else if (!/^\*\s*(?:int|internal|gzmt)\b/i.test(text)) report(line, '좌표 형식 확인 · * xyz 전하 다중도', 'warning')
      if (closed) i++
      else report(line, '좌표 블록 종료 기호 * 누락')
      continue
    }
    if (!text.startsWith('%')) {
      if (/^end\b/i.test(text)) report(line, '대응하는 블록 없는 end', 'warning')
      continue
    }
    const name = text.match(/^%\s*(\w+)/)?.[1].toLowerCase()
    if (name === 'coords') hasCoordinates = true
    const start = i
    while (i + 1 < lines.length && !/^[!%*]/.test(lines[i + 1].text)) i++
    const body = lines.slice(start, i + 1).map(row => row.text).join(' ')
    if (name === 'maxcore') {
      if (memoryLine) report(line, '%maxcore 중복 · ' + memoryLine + '행과 현재 설정 중 하나만 사용')
      else memoryLine = line
      if (!positive(body.match(/^%\s*maxcore\s*=?\s*([^\s;]+)/i)?.[1] ?? '')) {
        report(line, '%maxcore · 프로세스당 메모리(MB) 양의 정수 필요')
      }
      if (/\bend\b/i.test(body)) report(line, '%maxcore 뒤 end 제거 필요', 'warning')
    }
    if (name === 'pal') {
      parallel(line)
      const counts = Array.from(body.matchAll(/\bnprocs(?:_world)?\b\s*=?\s*([^\s;]*)/gi))
      if (counts.length > 1) report(line, '%pal · nprocs 중복')
      else if (!positive(counts[0]?.[1] ?? '')) report(line, '%pal · nprocs 뒤 양의 정수 필요')
    }
    if (name && blockNames.has(name)) {
      const ends = body.match(/\bend\b/gi)?.length ?? 0
      const nested = name === 'geom' ? body.match(/\b(?:constraints|scan)\b/gi)?.length ?? 0 : 0
      if (!ends || ends <= nested) report(line, '%' + name + ' 블록 종료 end 누락')
      else if (name === 'pal' && ends > 1) report(line, '%pal 종료 end 중복', 'warning')
    }
  }
  if (!hasCoordinates) {
    const message = /^\d+$/.test(lines[0].text) ? 'XYZ 파일 형식 · * xyz 전하 다중도 블록 필요' : '분자 좌표 누락 · * xyz 전하 다중도 블록 필요'
    report(lines[0].line, message)
  }
  return issues.sort((a, b) => a.line - b.line)
}
