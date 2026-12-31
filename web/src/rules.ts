export const roles = {
  wolf: ['狼人', '每晚先与队友密谈，再投刀。可以自刀、悍跳或倒钩。在自己的竞选、白天或平票发言时可以自爆。'],
  villager: ['平民', '夜间闭眼。白天找出发言漏洞，核对票型，和其他好人一起放逐所有狼人。'],
  seer: ['预言家', '每晚查验一位还没验过的其他玩家，得知对方是狼人还是好人。只有你能看到查验结果。'],
  witch: ['女巫', '解药和毒药各一瓶，每晚限用一瓶。只有首夜能自救，解药用掉后看不到刀口。毒药不能对自己用。'],
  hunter: ['猎人', '被狼刀、被放逐或因同守同救出局时可开枪带走一人，也可以放弃。中毒出局不能开枪。'],
  guard: [
    '守卫',
    '每晚守护一人，可自守或空守，不可连续两晚守护同一人。守护不能挡毒，守救同一刀口反而会出局。',
  ],
} as const
export type Role = keyof typeof roles
export const order = Object.keys(roles) as Role[]
export function roleStyle(r: Role) {
  const n = order.indexOf(r)
  return { backgroundPosition: (n % 3) * 50 + '% ' + Math.floor(n / 3) * 100 + '%' }
}
export function portrait(n: number) {
  return { backgroundPosition: (((n - 1) % 4) * 100) / 3 + '% ' + Math.floor((n - 1) / 4) * 50 + '%' }
}
export interface Line {
  day: number
  seat: number
  kind: 'judge' | 'private' | 'wolf' | 'vote' | 'speech'
  text: string
}
export type Action = { target: number } | { text: string } | { save: true } | { explode: true }
export const titles = {
  wolf_chat: '狼队夜谈',
  kill: '选择刀口',
  guard: '守护',
  inspect: '查验',
  witch: '用药',
  shoot: '开枪',
  speech: '自由发言',
  last_words: '遗言',
  pk: '平票辩护',
  vote: '放逐投票',
  run: '警长竞选',
  campaign: '竞选发言',
  withdraw: '决定退水',
  elect: '警长投票',
  election_pk: '竞选加赛',
  transfer: '警徽移交',
  direction: '发言顺序',
}
export type Kind = keyof typeof titles
export interface Prompt {
  kind: Kind
  text: string
  targets: number[]
  save?: number
  explode?: boolean
}
export interface Table {
  size: number
  seat: number
  day: number
  phase: 'night' | 'day' | 'over'
  role: Role
  turn: number
  mode: 'practice' | 'codex'
  alive: number[]
  wolves: number[]
  sheriff: number
  sheriff_enabled: boolean
  speaker: number
  prompt: Prompt | null
  events: Line[]
  winner: 'wolves' | 'good' | 'draw' | null
  roles: Record<number, Role> | null
  review: Line[] | null
  usage?: { calls: number; input: number; cached: number; output: number }
  players?: Record<number, { style: string; notes: string[] }>
}
export function caption(p: Prompt, n: number) {
  if (p.kind === 'run') return n ? '我要上警' : '不上警'
  if (p.kind === 'withdraw') return n ? '退水' : '继续竞选'
  if (p.kind === 'direction') return n === 1 ? '顺时针' : '逆时针'
  if (!n)
    return (
      (
        { kill: '空刀', guard: '空守', shoot: '不开枪', transfer: '撕毁警徽', witch: '不用药' } as Record<
          string,
          string
        >
      )[p.kind] || '弃票'
    )
  return (
    ((
      {
        witch: '毒',
        inspect: '查验',
        kill: '袭击',
        guard: '守护',
        shoot: '带走',
        transfer: '移交给',
      } as Record<string, string>
    )[p.kind] || '投给') +
    n +
    '号'
  )
}
export function source(line: Line) {
  if (line.kind === 'private') return line.seat + '号 · 私密'
  if (line.kind === 'vote') return '票型公布'
  return (line.seat ? line.seat + '号' : '法官') + (line.kind === 'wolf' ? ' · 狼队' : '')
}
export const guide = [
  [
    '阵营与胜负',
    '暗牌屠边局。好人放逐或淘汰全部狼人即胜。狼人使平民或神职任一类全部出局即胜。同时达到两方胜利条件时好人胜，12 天后仍未结束则和局。',
  ],
  [
    '入夜与天亮',
    '狼人各发一条密谈，收齐后共享，再独立投刀。非空目标中票数最高者中刀，并列随机，全弃空刀。预言家查验、守卫守护，女巫最后决定用药。天亮只公布出局名单。',
  ],
  [
    '警长竞选',
    '开启时首日先竞选再报死讯。上警者随机顺序发言后可退水。仅未上警者能投票。一人留警直接当选。无人、无票或复投再平则无警长。警长选发言方向、末置发言，放逐票计 1.5 票。出局可移交或撕毁警徽。',
  ],
  [
    '发言与放逐',
    '无警长时随机起点顺时针发言。所有人独立投票，不能投自己，收齐后公布票型。平票者依次辩护，其余人复投一次。再平、全弃或无人可复投时不放逐。',
  ],
  [
    '出局与自爆',
    '首夜及白天出局者有遗言。猎人先开枪再判胜负，胜负已定时直接结算。狼人可在自己公开发言时自爆，跳过剩余发言与投票入夜，竞选中自爆会流失警徽并结算首夜。',
  ],
  [
    '如何发言',
    '轮到你时点麦克风或按空格开麦，再点一次停止并检查文字，或在句末说“过麦”直接发送。也可以打字，按回车发送。投票与技能可点选，也可开麦说出选项，听完复述再单独说“确认”。点击头像可查看发言并做私人标记。',
  ],
]

export function instruction(p: Prompt) {
  if (p.kind === 'run') return '要参加警长竞选吗？'
  if (p.kind === 'withdraw') return '要退出竞选吗？退水后不能参与警长投票。'
  if (p.kind === 'direction') return '请选择发言方向。作为警长，你将最后发言。'
  return p.text
}
