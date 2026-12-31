import test from 'node:test'
import assert from 'node:assert/strict'
import { parseCommand, hint } from '../web/src/commands.ts'

const prompt = (kind, targets = [1, 2, 3, 10, 11, 12, 0], save) => ({ kind, text: '', targets, save })

function check(p, expected, ...phrases) {
  for (const phrase of phrases) {
    assert.deepEqual(parseCommand(p, phrase), expected, p.kind + ' ' + phrase)
  }
}

test('only standalone positive confirmation commits a draft', () => {
  const vote = prompt('vote')
  check(vote, 'confirm', '确认', '确认提交', '  确认 提交。', '确认！')
  check(vote, 'cancel', '取消', '取消选择', '重选。', '撤销')
  check(
    vote,
    null,
    '不要确认',
    '确认3号',
    '我取消确认',
    '确认吗',
    '确认？',
    '不确认',
    '确认投给3号',
    '确认，提交',
    '不，确认',
    '请确认',
    '取消确认',
    '取消后再确认',
    '选3号确认',
    '确认提交3号',
    '我确认',
    '确认确认',
    '3号，取消',
    '提交',
    '好',
    '过麦',
  )
})

test('day and election ballots accept only one unambiguous, eligible seat', () => {
  for (const kind of ['vote', 'elect']) {
    const p = prompt(kind)
    check(p, { target: 3 }, '投3', '3号', '三号', '我投给三号玩家', '我投票给３号。', '选择 三 号')
    check(p, { target: 2 }, '两号', '二號', '２')
    check(p, { target: 10 }, '十', '十号', '选10号位')
    check(p, { target: 11 }, '票给十一号', '我把票投给11号')
    check(p, { target: 12 }, '十二号', '投12')
    check(p, { target: 0 }, '弃票', '不投票', '我放弃', '我选择弃票', '选零')
    check(
      p,
      null,
      '13号',
      '第4号',
      '四号',
      '0号',
      '03号',
      '一二号',
      '1 2号',
      '1、2号',
      '投3号或者2号',
      '我不投3号',
      '3号改2号',
      '弃票选3号',
      '我3号',
      '投3号？',
      '投给',
      '不投3号投1号',
      '查验三号',
      '守三号',
      '撕毁警徽',
      '开枪',
      '',
    )
  }
  check(prompt('vote'), { target: 3 }, '放逐三号', '出三号')
  check(prompt('elect'), { target: 3 }, '警长选三号')
  check(prompt('elect'), null, '放逐三号')
})

test('night actions and hunter commands are scoped to the role and target list', () => {
  for (const [kind, verb, pass] of [
    ['guard', '守护', '空守'],
    ['kill', '刀', '空刀'],
    ['shoot', '带走', '不开枪'],
    ['transfer', '把警徽移交给', '撕毁警徽'],
  ]) {
    const p = prompt(kind, [1, 3, 0])
    check(p, { target: 3 }, verb + '三号', '我要' + verb + '3', '3号')
    check(p, { target: 0 }, pass, '放弃')
    check(p, null, verb + '两号', '不' + verb + '三号', '我选二号', '查验3号', pass + '3号')
    check(prompt(kind, [1]), null, pass, '0', '放弃')
  }
  const seer = prompt('inspect', [3, 11])
  check(seer, { target: 11 }, '查验十一号', '验11号', '我想查一下十一号', '我选择查验十一号')
  check(seer, null, '弃票', '空守', '不验', '0', '验1号', '放弃', '查查三号和十一号')
})

test('witch must name the potion, validate the actual victim, and disambiguate a refusal', () => {
  const both = prompt('witch', [1, 2, 3, 0], 3)
  check(both, { save: true }, '救', '救人', '用解药', '我救三号', '解药救3号', '使用解药救三号', '我选择救人')
  check(both, { target: 3 }, '毒三号', '毒杀三号', '我用毒药毒3号')
  check(both, { target: 0 }, '放弃', '不用药', '不救不毒')
  check(
    both,
    null,
    '救二号',
    '救六号',
    '毒六号',
    '三号',
    '我选3号',
    '先救后毒',
    '毒二号救三号',
    '我用药',
    '不救',
    '不毒',
    '毒',
    '毒药',
    '不用解药',
    '给3号',
    '解药给',
    '我不救三号',
    '过',
    '0',
  )
  const onlyPoison = prompt('witch', [3, 0])
  check(onlyPoison, null, '救人', '救三号', '三号', '用解药')
  check(onlyPoison, { target: 3 }, '毒三号')
  check(onlyPoison, { target: 0 }, '不毒')
  const onlySave = prompt('witch', [0], 2)
  check(onlySave, { save: true }, '救2号')
  check(onlySave, null, '毒2号', '救三号')
  check(onlySave, { target: 0 }, '不救')
})

test('sheriff participation, withdrawal, and direction are separate decisions', () => {
  const run = prompt('run', [6, 0]),
    withdraw = prompt('withdraw', [6, 0])
  check(run, { target: 6 }, '我要上警', '参选', '参加警长竞选')
  check(run, { target: 0 }, '不上警', '我不参选', '不参加警长竞选')
  check(run, null, '不上警改上警', '退水', '选1号', '警长', '可能上警')
  check(withdraw, { target: 6 }, '我要退水', '退出竞选')
  check(withdraw, { target: 0 }, '不退水', '继续竞选', '我继续参选')
  check(withdraw, null, '退水不退水', '上警', '放弃', '可能退水')
  const direction = prompt('direction', [1, 2])
  check(direction, { target: 1 }, '顺时针', '顺时针发言', '我选择顺时针', '1')
  check(direction, { target: 2 }, '逆时针', '逆时针发言', '选二')
  check(direction, null, '顺时针或逆时针', '我不想顺时针', '1号', '弃票', '向左')
})

test('speech never triggers a choice; hints avoid unavailable potions and pass commands', () => {
  for (const kind of ['speech', 'last_words', 'campaign', 'election_pk', 'wolf_chat', 'pk']) {
    const p = prompt(kind, [])
    check(p, null, '确认', '取消', '三号', '我投给三号', '自爆')
    assert.equal(hint(p), '')
  }
  for (const kind of [
    'run',
    'withdraw',
    'direction',
    'vote',
    'elect',
    'guard',
    'kill',
    'shoot',
    'transfer',
    'inspect',
    'witch',
  ]) {
    const text = hint(prompt(kind))
    assert.ok(text.startsWith('请说') && text.length < 35)
    assert.doesNotMatch(text, /过麦/)
  }
  assert.doesNotMatch(hint(prompt('witch', [0], 1)), /毒/)
  assert.doesNotMatch(hint(prompt('witch', [2, 0])), /救/)
  assert.match(hint(prompt('witch', [2, 0], 3)), /救3号.*毒.*不用药/)
})
