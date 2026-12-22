import { useLayoutEffect, useRef, useState } from 'react'
import { Annotation, Compartment, EditorState, Prec, StateField } from '@codemirror/state'
import {
  Decoration, drawSelection, EditorView, highlightActiveLine, highlightActiveLineGutter,
  highlightSpecialChars, hoverTooltip, keymap, lineNumbers,
} from '@codemirror/view'
import {
  acceptCompletion, autocompletion, closeBrackets, closeBracketsKeymap, snippetCompletion,
  type Completion, type CompletionContext,
} from '@codemirror/autocomplete'
import { bracketMatching, HighlightStyle, StreamLanguage, syntaxHighlighting } from '@codemirror/language'
import { defaultKeymap, history, historyKeymap, indentWithTab } from '@codemirror/commands'
import { highlightSelectionMatches, searchKeymap } from '@codemirror/search'
import { tags } from '@lezer/highlight'
import { elements, replaceCoords } from './chem'
import { diagnostics, type Diagnostic } from './diagnostics'
import './editor.css'

type EditorProps = {
  value: string
  onChange: (text: string) => void
  dark: boolean
  onRun: () => void
  onSave: () => void
  readOnly?: boolean
  onCursor?: (line: number, column: number) => void
}

function keywords(list: string, detail: string, type = 'keyword'): Completion[] {
  return list.split(' ').map(label => ({ label, detail, type }))
}

function snippet(label: string, detail: string, template: string) {
  return snippetCompletion(template, { label, detail, type: 'snippet' })
}

const methods = [
  ...keywords('SP', '단일점 에너지'),
  ...keywords('Opt TightOpt VeryTightOpt LooseOpt COpt', '구조 최적화'),
  ...keywords('OptTS', '전이 상태 최적화'),
  ...keywords('IRC', '고유 반응 좌표'),
  ...keywords('GOAT', '전역 최적화'),
  ...keywords('Freq NumFreq', '진동수 분석'),
  ...keywords('EnGrad NumGrad', '에너지 기울기'),
  ...keywords('HF RHF UHF ROHF', 'Hartree–Fock', 'function'),
  ...keywords('RKS UKS ROKS', 'Kohn–Sham', 'function'),
  ...keywords('B3LYP PBE PBE0 BP86 BLYP TPSS TPSSh B97M-V wB97X wB97X-D3 wB97X-D3BJ wB97X-D4 wB97X-V M06-2X B2PLYP', 'DFT 범함수', 'function'),
  ...keywords('Native-xTB1 Native-xTB2 Native-spxTB1 Native-spxTB2', 'ORCA 내장 xTB', 'function'),
  ...keywords('r2SCAN-3c B97-3c PBEh-3c HF-3c', '복합 계산법', 'function'),
  ...keywords('MP2 RI-MP2 CCSD CCSD(T) DLPNO-CCSD(T) DLPNO-CCSD(T1)', '전자 상관', 'function'),
  ...keywords('def2-SVP def2-TZVP def2-TZVPP def2-QZVP def2-QZVPP ma-def2-SVP ma-def2-TZVP cc-pVDZ cc-pVTZ aug-cc-pVDZ aug-cc-pVTZ', '기저 집합', 'type'),
  ...keywords('def2/J def2/JK def2-SVP/C def2-TZVP/C def2-TZVPP/C AutoAux', '보조 기저 집합', 'type'),
  ...keywords('RI RIJCOSX NoRI', '적분 근사'),
  ...keywords('D3BJ D4', '분산 보정'),
  ...keywords('DEFGRID1 DEFGRID2 DEFGRID3', '수치 적분 격자'),
  ...keywords('TightSCF VeryTightSCF NormalSCF LooseSCF SlowConv VerySlowConv', 'SCF 수렴'),
  ...keywords('TRAH NoTRAH', 'TRAH-SCF'),
  ...keywords('NoAutoStart', '초기 궤도 자동 재사용 해제'),
  ...keywords('TightPNO NormalPNO LoosePNO', 'DLPNO 임계값'),
  ...keywords('Angs', '입력 좌표 단위 · Å'),
  ...keywords('Bohrs', '입력 좌표 단위 · Bohr'),
  ...keywords('CPCM(Water) CPCM(Acetone) CPCM(Acetonitrile) CPCM(Ethanol) CPCM(Methanol) CPCM(Toluene) CPCM(THF)', '연속체 용매'),
  ...keywords('PAL2 PAL3 PAL4 PAL5 PAL6 PAL7 PAL8 PAL16 PAL32 PAL64', '병렬 프로세스 수'),
]

const coordinates = snippet('* xyz', '전하 · 다중도 · 직교 좌표', '* xyz #{1:0} #{2:1}\n#{3:C  0.0  0.0  0.0}\n*')
const blocks = [
  snippet('%pal', '병렬 프로세스 수', '%pal\n\tnprocs #{1:4}\nend'),
  snippet('%maxcore', '프로세스당 메모리 · MB', '%maxcore #{1:2000}'),
  snippet('%method', '계산 유형', '%method\n\tRunTyp #{1:Energy}\nend'),
  snippet('%basis', '원소별 기저 집합', '%basis\n\tNewGTO #{1:C} "#{2:def2-TZVP}" end\nend'),
  snippet('%scf', 'SCF 반복 설정', '%scf\n\tMaxIter #{1:250}\nend'),
  snippet('%geom', '구조 최적화 설정', '%geom\n\tMaxIter #{1:100}\nend'),
  snippet('%tddft', 'TD-DFT 들뜬 상태', '%tddft\n\tnroots #{1:10}\nend'),
  snippet('%cis', 'CIS 들뜬 상태', '%cis\n\tnroots #{1:10}\nend'),
  snippet('%casscf', '활성 공간 · 전자와 궤도 수', '%casscf\n\tnel #{1:2}\n\tnorb #{2:2}\nend'),
  snippet('%cpcm', 'SMD 용매 모델', '%cpcm\n\tsmd true\n\tSMDsolvent "#{1:water}"\nend'),
  snippet('%freq', '열화학 온도 · K', '%freq\n\tTemp #{1:298.15}\nend'),
  snippet('%output', '출력 수준', '%output\n\tPrintLevel #{1:Normal}\nend'),
]
const fieldOptions: Record<string, Completion[]> = {
  pal: [...keywords('nprocs nprocs_world', '병렬 프로세스 수'), ...keywords('nprocs_group', '하위 작업별 프로세스 수')],
  method: keywords('RunTyp Method Functional', '계산 방법 설정'),
  basis: [
    snippet('NewGTO', '원소별 기저 집합', 'NewGTO #{1:C} "#{2:def2-TZVP}" end'),
    ...keywords('Basis AuxJ AuxJK AuxC', '기저 집합 설정'),
  ],
  scf: keywords('MaxIter TolE TolRMSP TolMaxP Guess', 'SCF 설정'),
  geom: [
    ...keywords('MaxIter Calc_Hess Recalc_Hess TolE TolMaxG TolRMSG', '최적화 설정'),
    snippet('Constraints', '결합 길이 고정', 'Constraints\n\t{ B #{1:0} #{2:1} C }\nend'),
    snippet('Scan', '결합 길이 스캔', 'Scan\n\tB #{1:0} #{2:1} = #{3:1.0}, #{4:2.0}, #{5:11}\nend'),
  ],
  tddft: keywords('NRoots IRoot TDA Triplets MaxDim', 'TD-DFT 설정'),
  casscf: keywords('nel norb mult nroots maxiter', 'CASSCF 설정'),
  cpcm: keywords('SMD SMDsolvent epsilon refrac', '용매 설정'),
  freq: keywords('Temp Pressure', '열화학 설정'),
  output: keywords('PrintLevel Print', '출력 설정'),
}
const atomOptions = elements.map((label, i) => ({ label, detail: '원자 번호 ' + (i + 1), type: 'constant' }))
const templates = [
  snippet('! Opt', '구조 최적화 · 진동수', '! #{1:r2SCAN-3c} Opt Freq'),
  snippet('! SP', '단일점 에너지', '! #{1:B3LYP} #{2:def2-TZVP} D4 TightSCF SP'),
  ...blocks, coordinates,
]
const bareMethods = methods.map(option => ({ ...option, apply: '! ' + option.label }))

const fieldValues: Record<string, Completion[]> = {
  'method.runtyp': keywords('Energy Gradient Opt Scan', '계산 유형', 'constant'),
  'method.method': keywords('HF DFT', '계산 방법', 'constant'),
  'output.printlevel': keywords('Mini Small Normal Large', '출력 수준', 'constant'),
  'scf.guess': keywords('PModel PAtom Hueckel OneElec', '초기 궤도', 'constant'),
}
for (const name of ['geom.calc_hess', 'tddft.tda', 'tddft.triplets', 'cpcm.smd']) {
  fieldValues[name] = keywords('true false', '사용 여부', 'constant')
}

function completeOrca(context: CompletionContext) {
  const { state, pos, explicit } = context
  if (state.readOnly) return null
  const line = state.doc.lineAt(pos)
  const prefix = state.sliceDoc(line.from, pos)
  if (prefix.split('#').length % 2 === 0 || prefix.split('"').length % 2 === 0) return null
  const token = prefix.match(/[^\s!]*$/)![0]
  const from = pos - token.length
  if (!explicit && !token && !/^\s*!$/.test(prefix)) return null
  if (/^\s*!/.test(prefix)) {
    if (token.startsWith('%')) return null
    const suffix = state.sliceDoc(pos, line.to).match(/^[\w./()+-]*/)?.[0] ?? ''
    const previous = prefix.slice(0, prefix.length - token.length).toLowerCase().split(/[\s!]+/)
    const options = methods.filter(option => !previous.includes(option.label.toLowerCase()))
    return { from, to: pos + suffix.length, options, validFor: /^[\w./+-]*$/ }
  }
  if (/^\s*%\w*$/.test(prefix)) return { from, options: blocks, validFor: /^%\w*$/ }
  if (/^[+.\d-]/.test(token)) return null
  let ends = 0, nested = 0
  for (let i = line.number; i >= 1; i--) {
    const text = (i === line.number ? prefix : state.doc.line(i).text).replace(/#[^#]*#?/g, ' ').trim()
    if (/^\*\s*xyz\s/i.test(text)) {
      return i < line.number && /^\s*[a-z]{0,2}$/i.test(prefix) ? { from, options: atomOptions } : null
    }
    if (!text) continue
    if (i < line.number && /^[!*]/.test(text)) break
    ends += text.match(/\bend\b/gi)?.length ?? 0
    nested += text.match(/\b(?:constraints|scan|newgto|newecp|soscf)\b/gi)?.length ?? 0
    const block = text.match(/^%\s*(\w+)\b/)
    if (block) {
      let name = block[1].toLowerCase()
      if (name === 'cis') name = 'tddft'
      const options = Object.hasOwn(fieldOptions, name) ? fieldOptions[name] : null
      if (!options || ends > nested) break
      const before = prefix.slice(0, prefix.length - token.length).trim().replace(/^%\s*\w+\s*/, '')
      const field = before.match(/(\w+)\s*=?\s*$/)?.[1].toLowerCase()
      if (field) {
        const values = fieldValues[name + '.' + field]
        if (values) return { from, options: values }
        if (options.some(o => o.label.toLowerCase() === field)) return null
      }
      return { from, options: [...options, { label: 'end', detail: '블록 종료', type: 'keyword' }] }
    }
  }
  if (/^\s*\*\s*\w*$/.test(prefix)) {
    return { from: line.from + prefix.indexOf('*'), options: [coordinates] }
  }
  if (/^\s*$/.test(prefix)) return explicit ? { from, options: templates } : null
  if (/^\s*[a-z][\w./()+-]*$/i.test(prefix) && !/^end$/i.test(token)) return { from, options: bareMethods }
  return null
}

const basis = new Set(methods.filter(item => item.type === 'type').map(item => item.label.toLowerCase()))
const orcaLanguage = StreamLanguage.define({
  name: 'orca',
  languageData: { commentTokens: { line: '#' } },
  startState: () => ({ coords: false, simple: false }),
  token(stream, state) {
    if (stream.sol()) state.simple = false
    if (stream.eatSpace()) return null
    if (stream.match(/^#[^#]*#?/)) return 'comment'
    if (stream.match(/^"[^"]*"?/)) return 'string'
    if (stream.match(/^\*\s*xyz\b/i)) {
      state.coords = true
      return 'keyword'
    }
    if (stream.match(/^\*/)) {
      state.coords = false
      return 'keyword'
    }
    if (stream.match(/^!/)) {
      state.simple = true
      return 'keyword'
    }
    if (stream.match(/^(?:%\w+|end\b)/i)) return 'keyword'
    if (stream.match(/^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[de][+-]?\d+)?/i)) return 'number'
    if (stream.match(/^[\w./()+-]+/)) {
      if (state.coords) return 'atom'
      if (!state.simple) return 'variableName'
      return basis.has(stream.current().toLowerCase()) ? 'typeName' : 'name'
    }
    stream.next()
    return null
  },
})

const syntax = HighlightStyle.define([
  { tag: tags.name, color: 'var(--cm-method)' },
  { tag: tags.variableName, color: 'var(--cm-field)' },
  { tag: tags.typeName, color: 'var(--cm-basis)' },
  { tag: tags.keyword, color: 'var(--cm-keyword)', fontWeight: '600' },
  { tag: [tags.atom, tags.string], color: 'var(--cm-atom)' },
  { tag: tags.number, color: 'var(--cm-number)' },
  { tag: tags.comment, color: 'var(--cm-comment)', fontStyle: 'italic' },
])

function pasteXYZ(event: ClipboardEvent, view: EditorView, showError: (message: string) => void) {
  const text = event.clipboardData?.getData('text/plain') ?? ''
  if (view.state.readOnly || !/^\s*\d+[ \t]*\r?\n[^\n]*\n\s*\S/.test(text)) return false
  // A complete XYZ describes a whole structure, even if pasted mid-row.
  // Keep charge, spin and other input blocks intact in one undoable edit.
  const doc = view.state.doc.toString()
  let insert: string
  try {
    insert = replaceCoords(doc, text)
  } catch (error) {
    showError(error instanceof Error ? error.message : 'XYZ 형식 확인 필요')
    return true
  }
  const header = /^\s*\*\s*xyz\b[^\n]*\n/im.exec(insert)
  const anchor = header ? header.index + header[0].length : insert.length
  view.dispatch({
    changes: { from: 0, to: doc.length, insert }, selection: { anchor },
    userEvent: 'input.paste', scrollIntoView: true,
  })
  return true
}

function highlightDiagnostics(state: EditorState) {
  const messages = new Map<number, Diagnostic[]>()
  for (const item of diagnostics(state.doc.toString())) {
    if (!messages.has(item.line)) messages.set(item.line, [])
    messages.get(item.line)!.push(item)
  }
  const marks = []
  for (const [index, list] of messages) {
    const line = state.doc.line(index)
    const start = line.text.search(/\S/)
    if (start === -1) continue
    const level = list.some(item => item.level === 'error') ? 'error' : 'warning'
    marks.push(Decoration.mark({ class: 'orca-' + level }).range(line.from + start, line.to))
  }
  return { messages, marks: Decoration.set(marks) }
}

const diagnosticField = StateField.define({
  create: highlightDiagnostics,
  update: (previous, transaction) => transaction.docChanged ? highlightDiagnostics(transaction.state) : previous,
  provide: field => EditorView.decorations.from(field, data => data.marks),
})
const diagnosticHint = hoverTooltip((view, pos) => {
  const line = view.state.doc.lineAt(pos)
  const messages = view.state.field(diagnosticField).messages.get(line.number)
  if (!messages) return null
  return {
    pos: line.from, end: line.to, above: true,
    create() {
      const dom = document.createElement('div')
      dom.className = 'orca-hint'
      for (const item of messages) {
        const row = document.createElement('div')
        row.className = 'orca-hint-' + item.level
        row.textContent = (item.level === 'error' ? '오류 · ' : '주의 · ') + item.message
        dom.append(row)
      }
      return { dom }
    },
  }
}, { hoverTime: 275, hideOnChange: true })

const external = Annotation.define<boolean>()
const mode = new Compartment()
function settings(dark: boolean, readOnly?: boolean) {
  return [EditorView.darkTheme.of(dark), EditorState.readOnly.of(!!readOnly), EditorView.editable.of(!readOnly)]
}

export default function Editor(props: EditorProps) {
  const container = useRef<HTMLDivElement>(null)
  const editor = useRef<EditorView | null>(null)
  const latest = useRef(props)
  const [pasteError, setPasteError] = useState('')
  useLayoutEffect(() => {
    if (!pasteError) return
    const timer = window.setTimeout(() => setPasteError(''), 5000)
    return () => window.clearTimeout(timer)
  }, [pasteError])
  useLayoutEffect(() => { latest.current = props })

  useLayoutEffect(() => {
    const view = new EditorView({
      parent: container.current!,
      doc: latest.current.value,
      extensions: [
        mode.of(settings(latest.current.dark, latest.current.readOnly)),
        lineNumbers(), highlightActiveLineGutter(), highlightSpecialChars(), history(), drawSelection(),
        highlightActiveLine(), highlightSelectionMatches(), bracketMatching(), closeBrackets(),
        orcaLanguage, syntaxHighlighting(syntax), diagnosticField, diagnosticHint,
        EditorView.contentAttributes.of({ 'aria-label': 'ORCA 입력 코드', spellcheck: 'false', autocapitalize: 'off', autocorrect: 'off' }),
        EditorView.domEventHandlers({ paste: (event, view) => pasteXYZ(event, view, setPasteError) }),
        autocompletion({ override: [completeOrca], activateOnTypingDelay: 100 }),
        Prec.highest(keymap.of([
          { key: 'Mod-Enter', run: () => { if (!latest.current.readOnly) latest.current.onRun(); return true } },
          { key: 'Mod-s', run: () => { if (!latest.current.readOnly) latest.current.onSave(); return true } },
          { key: 'Tab', run: acceptCompletion },
        ])),
        keymap.of([...closeBracketsKeymap, ...defaultKeymap, ...searchKeymap, ...historyKeymap, indentWithTab]),
        EditorView.updateListener.of(update => {
          if (update.docChanged && !update.transactions.some(t => t.annotation(external))) {
            setPasteError('')
            latest.current.onChange(update.state.doc.toString())
          }
          if (update.selectionSet || update.docChanged) {
            const pos = update.state.selection.main.head
            const line = update.state.doc.lineAt(pos)
            latest.current.onCursor?.(line.number, pos - line.from + 1)
          }
        }),
      ],
    })
    editor.current = view
    latest.current.onCursor?.(1, 1)
    return () => {
      editor.current = null
      view.destroy()
    }
  }, [])

  useLayoutEffect(() => {
    const view = editor.current!
    if (props.value.replace(/\r\n/g, '\n') !== view.state.doc.toString()) {
      view.dispatch({ changes: { from: 0, to: view.state.doc.length, insert: props.value }, annotations: external.of(true) })
    }
  }, [props.value])

  useLayoutEffect(() => {
    editor.current!.dispatch({ effects: mode.reconfigure(settings(props.dark, props.readOnly)) })
  }, [props.dark, props.readOnly])

  return <div className={'orca-code' + (props.dark ? ' dark-code' : '')}>
    <div className="orca-code-host" ref={container} />
    {pasteError && <div className="orca-paste-error" role="status">{pasteError}</div>}
  </div>
}
