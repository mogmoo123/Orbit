export type Atom = { symbol: string; x: number; y: number; z: number }

export const elements = (
  'H He Li Be B C N O F Ne Na Mg Al Si P S Cl Ar K Ca Sc Ti V Cr Mn Fe Co Ni Cu Zn Ga Ge As Se Br Kr ' +
  'Rb Sr Y Zr Nb Mo Tc Ru Rh Pd Ag Cd In Sn Sb Te I Xe Cs Ba La Ce Pr Nd Pm Sm Eu Gd Tb Dy Ho Er Tm Yb Lu ' +
  'Hf Ta W Re Os Ir Pt Au Hg Tl Pb Bi Po At Rn Fr Ra Ac Th Pa U Np Pu Am Cm Bk Cf Es Fm Md No Lr Rf Db ' +
  'Sg Bh Hs Mt Ds Rg Cn Nh Fl Mc Lv Ts Og'
).split(' ')

const symbols = new Map(elements.map(symbol => [symbol.toLowerCase(), symbol]))
const decimal = /^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eEdD][+-]?\d+)?$/
const xyzHeader = /^\*\s*xyz(file)?\s+[+-]?\d+\s+0*[1-9]\d*(?=\s|$)/i
// CODATA 2022. All Atom values exposed to the preview and XYZ tools are in Å.
const bohrAngstrom = 0.529177210544

function clean(line: string) {
  return line.replace(/#[^#\r\n]*(?:#|$)/gm, ' ').trim()
}

export function coordinateScale(input: string): number | null {
  let bohrs = false, angs = false
  for (const line of clean(input).split(/\r\n?|\n/)) {
    if (!/^\s*!/.test(line)) continue
    bohrs ||= /(?:!|\s)bohrs(?=\s|$)/i.test(line)
    angs ||= /(?:!|\s)angs(?=\s|$)/i.test(line)
  }
  return bohrs && angs ? null : bohrs ? bohrAngstrom : 1
}

export function parseAtomRow(text: string, scale = 1): Atom | null {
  const [label, ...fields] = text.trim().split(/\s+/)
  const symbol = symbols.get(label.toLowerCase())
  if (!symbol || fields.length !== 3 || !fields.every(v => decimal.test(v))) return null
  const [x, y, z] = fields.map(v => Number(v.replace(/[dD]/, 'E')) * scale)
  return [x, y, z].every(Number.isFinite) ? { symbol, x, y, z } : null
}

// Never return a partial molecule while the editor contains incomplete rows.
export function parseAtoms(text: string): Atom[] {
  const lines = text.trim().split(/\r\n?|\n/)
  let rows = lines
  let count: number | undefined
  let scale = 1
  if (/^\d+$/.test(lines[0].trim())) {
    count = Number(lines[0])
    rows = lines.slice(2)
    if (!count || rows.length !== count) return []
  } else {
    const start = lines.findIndex(line => /^\*\s*xyz\b/i.test(clean(line)))
    if (start >= 0) {
      const header = clean(lines[start])
      if (xyzHeader.exec(header)?.[0] !== header) return []
      const end = lines.findIndex((line, i) => i > start && clean(line) === '*')
      if (end < 0 || lines.slice(end + 1).some(line => clean(line).startsWith('*'))) return []
      const factor = coordinateScale(text)
      if (!factor || lines.some(line => /^%\s*coords\b/i.test(clean(line)))) return []
      scale = factor
      rows = lines.slice(start + 1, end)
    }
  }
  const atoms: Atom[] = []
  for (const row of rows) {
    const line = clean(row)
    if (!line) continue
    const atom = parseAtomRow(line, scale)
    if (!atom) return []
    atoms.push(atom)
  }
  return count !== undefined && count !== atoms.length ? [] : atoms
}

function formatCoordinate(n: number) {
  if (!Number.isFinite(n)) throw new Error('XYZ 좌표 수치 범위 초과')
  const fixed = n.toFixed(10)
  return (Number(fixed) === n ? fixed : String(n)).padStart(15)
}

function formatRows(atoms: Atom[], scale = 1) {
  return atoms.map(({ symbol, x, y, z }) =>
    symbol.padEnd(2) + ' ' + [x, y, z].map(n => formatCoordinate(n / scale)).join(' '),
  )
}

export function toXYZ(atoms: Atom[], comment = ''): string {
  if (atoms.some(a => !symbols.has(a.symbol.toLowerCase()))) throw new Error('XYZ 원소 기호 확인 필요')
  return [atoms.length, comment.replace(/[\r\n]+/g, ' '), ...formatRows(atoms), ''].join('\n')
}

export function replaceCoords(input: string, xyz: string): string {
  const atoms = parseAtoms(xyz)
  if (!atoms.length) throw new Error('XYZ 원자 수·주석 행·원소 기호·좌표 3열 확인 필요')
  const eol = input.includes('\r\n') ? '\r\n' : '\n'
  const lines = input.split(/\r\n?|\n/)
  const code = lines.map(clean)
  const start = code.findIndex(line => xyzHeader.test(line))
  const scale = coordinateScale(input)
  if (!scale) throw new Error('좌표 단위 중복 · Angs 또는 Bohrs 하나만 지정')
  const rows = formatRows(atoms, scale)
  if (code.some(line => /^%\s*coords\b/i.test(line) || (/^\*\s*\w/.test(line) && !xyzHeader.test(line)))) {
    throw new Error('좌표 교체 형식 · * xyz 전하 다중도')
  }
  if (start < 0) {
    if (code.some(line => line.startsWith('*'))) throw new Error('좌표 시작 행 확인 필요 · * xyz 전하 다중도')
    const prefix = input.trimEnd()
    return (prefix ? prefix + eol + eol : '') + ['* xyz 0 1', ...rows, '*', ''].join(eol)
  }
  if (code.slice(start + 1).some(line => xyzHeader.test(line))) {
    throw new Error('좌표 블록 여러 개 · 단일 블록 선택 필요')
  }
  if (xyzHeader.exec(code[start])?.[1]) {
    const header = code[start].replace(/xyzfile/i, 'xyz').match(/^\*\s*xyz\s+[+-]?\d+\s+\d+/i)!
    lines.splice(start, 1, header[0], ...rows, '*')
  } else {
    const end = code.indexOf('*', start + 1)
    if (end === -1) throw new Error('좌표 블록 종료 기호 * 누락')
    if (xyzHeader.exec(code[start])?.[0] !== code[start] || code.filter(s => s === '*').length !== 1) {
      throw new Error('좌표 블록 형식 확인 필요 · * xyz 전하 다중도')
    }
    // Do not silently destroy ghost/fragment labels, custom bases, or other directives.
    if (code.slice(start + 1, end).some(line => /[:>{}()]|^[!%]|^(?:da|x|xx|q|d|t|new\w*|end)\b|\b[zm]\s*=/i.test(line))) {
      throw new Error('특수 원자·추가 설정 포함 · 좌표 직접 편집 필요')
    }
    lines.splice(start + 1, end - start - 1, ...rows)
  }
  return lines.join(eol)
}

export function getResources(input: string): { cores: number | null; maxcore: number | null } {
  const code = clean(input)
  const block = code.match(/%\s*pal\b([^%]*?)(?:\bend\b|%|$)/i)?.[1]
  const processes = block?.match(/\bnprocs(?:_world)?\s*=?\s*(\d+)(?=[;\s]|$)/i)?.[1]
  const pal = code.match(/^[ \t]*![^\r\n]*?\bpal(\d+)\b/im)?.[1]
  const memory = code.match(/%\s*maxcore\s*=?\s*(\d+)(?=[;\s]|$)/i)?.[1]
  return {
    cores: processes || pal ? Number(processes ?? pal) : null,
    maxcore: memory ? Number(memory) : null,
  }
}
