import type { Prompt, Action } from './rules'

const numbers = '零 一 二 三 四 五 六 七 八 九 十 十一 十二'.split(' ')

// A bare seat is enough for these choices. Extra words must name the current action.
const verbs: Partial<Record<Prompt['kind'], RegExp>> = {
  vote: /^(?:(?:把票)?投票?给?|票给|出|放逐)$/,
  elect: /^(?:(?:把票)?投票?给?|票给|选举|警长选)$/,
  kill: /^(?:刀|刀掉|袭击|杀|杀掉|投刀给?)$/,
  guard: /^(?:守|守护|保护)$/,
  inspect: /^(?:查验?|验|检查)(?:一下)?$/,
  shoot: /^(?:开枪|带走|开枪带走|开枪打|打|射击|枪)$/,
  transfer: /^(?:把?警徽)?(?:移交给?|传给|交给|给)$/,
}

const skip: Partial<Record<Prompt['kind'], RegExp>> = {
  vote: /^(?:弃票|不投票?|放弃投票)$/,
  elect: /^(?:弃票|不投票?|放弃投票)$/,
  kill: /^(?:空刀|不刀|弃票|放弃投刀)$/,
  guard: /^(?:空守|不守|放弃守护)$/,
  shoot: /^(?:不开枪|不带人|放弃开枪)$/,
  transfer: /^(?:撕(?:毁|掉)?警徽|放弃移交)$/,
  witch: /^(?:不用药|不使用药物|不救不毒|放弃用药)$/,
}

const save = /^(?:救|救下|救活|救人|救刀口|(?:用|使用)?解药(?:救|给)?)$/
const poison = /^(?:毒|毒杀|毒死|(?:用|使用)?毒药(?:毒|给)?)$/

export function parseCommand(p: Prompt, text: string): Action | 'cancel' | 'confirm' | null {
  if (!p.targets.length && !p.save) return null
  const phrase = text
    .normalize('NFKC')
    .trim()
    .replace(/[。!.]$/u, '')
  // Don't turn two separate numbers into one, e.g. “1 2” into “12”.
  if (/[0-9零一二两三四五六七八九十]\s+[0-9零一二两三四五六七八九十]/u.test(phrase)) return null
  const raw = phrase.replace(/\s+/gu, '').replaceAll('號', '号')
  // These are whole, standalone utterances. Never infer confirmation from a choice.
  if (raw === '确认' || raw === '确认提交') return 'confirm'
  if (/^(?:取消|取消选择|撤销|重选)$/.test(raw)) return 'cancel'

  const target = (n: number): Action | null => (p.targets.includes(n) ? { target: n } : null)
  const cmd = raw
    .replace(/^(?:我(?:要|决定|想)?|请)/, '')
    .replace(/^选择(?![0-9零一二两三四五六七八九十])/, '')
  if (p.kind !== 'witch' && /^(?:选(?:择)?)?[0零]$/.test(cmd)) return target(0)
  if (p.kind === 'run' || p.kind === 'withdraw') {
    const choices = p.targets.filter((n) => n > 0)
    const own = choices.length === 1 && choices[0] ? target(choices[0]) : null
    if (p.kind === 'run') {
      if (/^(?:上警|参选|参加(?:警长)?竞选|竞选警长)$/.test(cmd)) return own
      if (/^(?:不上警|不参选|不参加(?:警长)?竞选|放弃竞选)$/.test(cmd)) return target(0)
    } else {
      if (/^(?:退水|退出竞选|放弃竞选)$/.test(cmd)) return own
      if (/^(?:不退水|继续竞选|继续参选)$/.test(cmd)) return target(0)
    }
    return null
  }
  if (p.kind === 'direction') {
    if (/^(?:选(?:择)?)?(?:顺时针(?:发言)?|[1一])$/.test(cmd)) return target(1)
    if (/^(?:选(?:择)?)?(?:逆时针(?:发言)?|[2二])$/.test(cmd)) return target(2)
    return null
  }

  if (skip[p.kind]?.test(cmd) || /^(?:放弃|跳过)$/.test(cmd)) return target(0)
  if (p.kind === 'witch') {
    if (p.save && save.test(cmd) && !cmd.endsWith('给')) return { save: true }
    if (!p.save && cmd === '不毒') return target(0)
    if (!p.targets.some((n) => n > 0) && cmd === '不救') return target(0)
  }

  // Enumerate the complete seat suffix, then validate the full prefix. This rejects
  // corrections, negatives, other actions, questions and multiple seat numbers.
  const match = /^(.*?)(1[0-2]|[1-9]|十[一二]?|[一二两三四五六七八九])(?:号(?:位|玩家)?)?$/.exec(cmd)
  if (!match) return null
  const [, prefix = '', number = ''] = match
  const seat = number === '两' ? 2 : Number(number) || numbers.indexOf(number)
  if (p.kind === 'witch') {
    if (save.test(prefix) && seat === p.save) return { save: true }
    return poison.test(prefix) ? target(seat) : null
  }
  const allowed = verbs[p.kind]
  if (!allowed) return null
  if ((!prefix && raw === cmd) || /^选(?:择)?$/.test(prefix) || allowed.test(prefix)) return target(seat)
  return null
}

export function hint(p: Prompt): string {
  switch (p.kind) {
    case 'run':
      return '请说上警或不上警。'
    case 'withdraw':
      return '请说退水或继续竞选。'
    case 'direction':
      return '请说顺时针或逆时针。'
    case 'witch': {
      const options = []
      if (p.save) options.push('救' + p.save + '号')
      if (p.targets.some((n) => n > 0)) options.push('毒几号')
      if (p.targets.includes(0)) options.push('不用药')
      return '请说' + options.join('，或') + '。'
    }
    case 'guard':
      return '请说守护几号，或空守。'
    case 'inspect':
      return '请说查验几号。'
    case 'kill':
      return '请说刀几号，或空刀。'
    case 'shoot':
      return '请说带走几号，或不开枪。'
    case 'transfer':
      return '请说警徽给几号，或撕毁警徽。'
    case 'elect':
    case 'vote':
      return '请说投给几号，或弃票。'
    default:
      return ''
  }
}
