<script setup lang="ts">
import { ref, computed, watch, nextTick } from 'vue'
import {
  AudioLines,
  BookOpen,
  Settings2,
  Volume2,
  VolumeX,
  Mic,
  MicOff,
  Send,
  Play,
  Pause,
  SkipForward,
  Check,
  Moon,
  Sun,
  Users,
  LockKeyhole,
  ScrollText,
  LogOut,
  X,
  FastForward,
  Crown,
  Eye,
  NotebookPen,
  ArrowRight,
  ChevronDown,
  ChevronRight,
  RefreshCcw,
  Skull,
  Swords,
  Orbit,
  Dices,
  Headphones,
  LoaderCircle,
} from 'lucide-vue-next'
import { roles, order, guide, roleStyle, portrait, source, caption, instruction, type Line } from './rules'
import { useGame } from './useGame'

const {
  status,
  mode,
  size,
  sheriff,
  seat,
  table: t,
  overlay,
  active,
  text,
  audio,
  local,
  rate,
  paused,
  instant,
  spoken,
  listening,
  busy,
  progress,
  error,
  toast,
  draft,
  revealed,
  marks,
  note,
  isOut,
  prompt: p,
  writing,
  playerTarget,
  actionName,
  ready,
  titles,
  sample,
  tryMic,
  handsFree,
  heard,
  hint,
  voice,
  recorder,
  toggleMic,
  check,
  setSize,
  start,
  leave,
  choose,
  accept,
  togglePause,
  toggleSound,
  toggleSpeed,
  show,
  sendText,
  submit,
  retry,
  replay,
  silence,
} = useGame()
const tab = ref('全部'),
  journalTab = ref('全局记录'),
  log = ref<HTMLElement>(),
  dialog = ref<HTMLDialogElement>()
const nearBottom = ref(true),
  unseen = ref(false)
const pack = computed(() => order.slice(0, size.value === 9 ? 5 : 6))
const won = computed(() =>
  t.value?.winner === 'wolves' ? '狼人阵营获胜' : t.value?.winner === 'good' ? '好人阵营获胜' : '平局',
)
const speaker = computed(() => (spoken.value ? spoken.value.seat : t.value?.speaker || 0))
const target = computed(() => (draft.value && 'target' in draft.value ? draft.value.target : -1))
const shown = computed(
  () =>
    t.value?.events.filter(
      (e) =>
        tab.value === '全部' ||
        (tab.value === '票型'
          ? e.kind === 'vote'
          : tab.value === '私密'
            ? ['wolf', 'private'].includes(e.kind)
            : e.kind === 'speech'),
    ) || [],
)
const privateLines = computed(() => t.value?.events.filter((e) => ['wolf', 'private'].includes(e.kind)) || [])
const seatLines = computed(() => t.value?.events.filter((e) => e.seat === active.value) || [])
const markLabels = ['好人', '疑狼', '神职', '金水', '查杀', '清除']
const light = computed(() => t.value?.phase === 'day')
const details = computed(() => [...Array(size.value)].map((_, i) => i + 1))
function clickPlayer(n: number) {
  if (ready.value && playerTarget.value && p.value?.targets.includes(n)) choose({ target: n })
  else show('player', n)
}
function scrollToEnd() {
  if (log.value) log.value.scrollTop = log.value.scrollHeight
  nearBottom.value = true
  unseen.value = false
}
function scrollCheck() {
  const box = log.value!
  nearBottom.value = box.scrollHeight - box.scrollTop - box.clientHeight < 64
  if (nearBottom.value) unseen.value = false
}
watch(
  () => shown.value.length,
  async () => {
    await nextTick()
    if (nearBottom.value) scrollToEnd()
    else unseen.value = true
  },
)
watch(tab, async () => {
  await nextTick()
  scrollToEnd()
})
watch(overlay, async (panel, last) => {
  await nextTick()
  if (panel && dialog.value) {
    if (!dialog.value.open) dialog.value.showModal()
    dialog.value.scrollTop = 0
  } else dialog.value?.close()
  if (panel === 'identity' || last === 'identity') {
    tab.value = '全部'
    scrollToEnd()
  }
  if (panel === 'review') journalTab.value = '全局记录'
})
function exitModal() {
  if (overlay.value === 'identity' && !revealed.value) return
  accept()
}
function pickMark(label: string) {
  marks.value[active.value] = label === '清除' ? '' : label
  accept()
}
function isActive(e: Line) {
  return spoken.value === e
}
function testAudio() {
  void voice.speak(0, '天黑请闭眼。请狼人睁眼。', rate.value)
}
function title(n: number) {
  return n + ' 号' + (n === seat.value ? ' · 我' : '')
}
function closeTable() {
  void leave()
  tab.value = '全部'
}
function selectReview(tabName: string, n?: number) {
  active.value = n || active.value || 1
  journalTab.value = tabName
}
function exportGame() {
  const v = t.value
  if (!v?.winner) return
  const rows = [
    won.value,
    '',
    ...details.value.map((n) => title(n) + ' · ' + roles[v.roles![n]][0]),
    '',
    ...v.review!.map((e) => '第' + e.day + '天  ' + source(e) + '  ' + e.text),
    '',
    '玩家笔记',
  ]
  for (const [s, b] of Object.entries(v.players!)) rows.push(s + '号 ' + b.style, ...b.notes, '')
  if (note.value) rows.push('我的笔记', note.value)
  const a = document.createElement('a')
  a.href = URL.createObjectURL(new Blob([rows.join('\n')], { type: 'text/plain;charset=utf-8' }))
  a.download = '雾隐村-对局复盘.txt'
  a.click()
  setTimeout(() => URL.revokeObjectURL(a.href), 1000)
}
</script>
<template>
  <div class="page" :class="{ playing: t, day: light }">
    <header>
      <div class="brand"><img src="/mark.svg" alt="" />雾隐村<span v-if="t">狼人杀</span></div>
      <div v-if="t" class="clock">
        <component :is="light ? Sun : Moon" />{{
          t.winner ? '已结算' : '第 ' + t.day + (light ? ' 天' : ' 夜')
        }}
        <span><Users />{{ t.alive.length }} / {{ size }}</span>
      </div>
      <nav>
        <button class="tool" title="游戏规则" aria-label="游戏规则" @click="show('rules')">
          <BookOpen /><span>规则</span>
        </button>
        <button
          class="tool"
          :title="audio ? '关闭播报' : '开启播报'"
          :aria-label="audio ? '关闭播报' : '开启播报'"
          @click="toggleSound"
        >
          <Volume2 v-if="audio" /><VolumeX v-else />
        </button>
        <button class="tool" title="声音与设置" aria-label="声音与设置" @click="show('settings')">
          <Settings2 />
        </button>
        <button
          v-if="t"
          class="tool"
          title="离开对局"
          aria-label="离开对局"
          @click="t.winner ? closeTable() : show('exit')"
        >
          <LogOut />
        </button>
      </nav>
    </header>
    <main v-if="!t" class="lobby">
      <div class="setup">
        <div class="kicker"><i /> WEREWOLF <i /></div>
        <h1>狼人杀</h1>
        <div class="tagline">天黑请闭眼，天亮辨真言。</div>
        <div class="modes">
          <button
            v-for="n in [9, 12]"
            :key="n"
            :class="{ chosen: size === n }"
            :aria-pressed="size === n"
            @click="setSize(n)"
          >
            <component :is="n === 9 ? Users : Swords" /><span
              >{{ n }} 人{{ n === 9 ? '经典局' : '进阶局' }}</span
            >
            <Check v-if="size === n" />
          </button>
        </div>
        <div class="lineup">
          <button v-for="(r, i) in pack" :key="r" @click="show('rules')" :title="roles[r][1]">
            <div class="card-art" :style="roleStyle(r)">
              <b v-if="i < 2">×{{ size / 3 }}</b>
            </div>
            {{ roles[r][0] }}
          </button>
        </div>
        <div class="options">
          <label
            ><Dices /><select v-model="seat" aria-label="我的座位">
              <option :value="0">随机座位</option>
              <option v-for="n in size" :key="n" :value="n">{{ n }} 号位</option></select
            ><ChevronDown
          /></label>
          <label
            ><Crown />警长<button
              role="switch"
              aria-label="警长竞选"
              :aria-checked="sheriff"
              @click="sheriff = !sheriff"
            ></button
          ></label>
          <label
            ><Orbit /><select v-model="mode" aria-label="玩家模式">
              <option value="codex">Codex 对局</option>
              <option value="practice">离线练习</option></select
            ><ChevronDown
          /></label>
        </div>
        <button class="gold begin" :disabled="busy || (mode === 'codex' && !status?.codex)" @click="start">
          <LoaderCircle class="spin" v-if="busy" />{{ busy ? '准备中' : '开始游戏'
          }}<ArrowRight v-if="!busy" />
        </button>
        <div class="small center account">
          <template v-if="error || (status && mode === 'codex' && !status.codex)">
            <span class="danger">{{ error || '请先在终端执行 codex login 并登录 ChatGPT' }}</span>
            <button @click="check" aria-label="重新检查"><RefreshCcw /></button>
          </template>
          <template v-else-if="mode === 'codex'"
            ><i class="status" /> {{ status?.codex ? 'Codex 已登录' : '检查登录中' }} ·
            {{ size - 1 }} 位独立玩家使用你的 Codex 额度</template
          >
          <template v-else>练习局使用本地规则玩家，不消耗 Codex 额度</template>
        </div>
      </div>
      <button class="soundinfo" @click="show('settings')">
        <Headphones />{{ audio ? '语音已开启' : '文字模式' }}<i />{{
          status?.asr && local ? '本地识别' : '浏览器识别'
        }}<ChevronRight />
      </button>
    </main>
    <main v-else class="game">
      <section class="seats" aria-label="玩家座位">
        <button
          v-for="n in details"
          :key="n"
          class="seat"
          :aria-label="title(n)"
          :style="{ '--row': n > size / 2 ? size - n + 1 : n, '--column': n > size / 2 ? 1 : 3 }"
          :class="{
            out: !t.alive.includes(n),
            me: seat === n,
            talk: speaker === n,
            available: ready && playerTarget && p?.targets.includes(n),
            selected: playerTarget && target === n,
          }"
          @click="clickPlayer(n)"
        >
          <div class="image">
            <div class="portrait" :style="portrait(n)" />
            <Skull v-if="!t.alive.includes(n)" />
            <div v-if="t.sheriff === n" class="sheriff" title="警长"><Crown /></div>
          </div>
          <div class="seat-copy">
            <strong>{{ n }} 号 <small v-if="n === seat">我</small></strong>
            <span v-if="t.roles">{{ roles[t.roles[n]][0] }}</span>
            <span v-else-if="!t.alive.includes(n)">出局</span>
            <span v-else-if="speaker === n" class="gold-text">{{
              spoken || n === seat ? '发言中' : '思考中'
            }}</span>
            <span v-else-if="n === seat">{{ roles[t.role][0] }}</span>
            <span v-else-if="t.wolves.includes(n)" class="danger">狼队友</span>
            <span v-else-if="marks[n]" class="gold-text">{{ marks[n] }}</span>
            <span v-else>{{ t.sheriff === n ? '警长' : mode === 'practice' ? '练习玩家' : 'Codex' }}</span>
          </div>
          <Check v-if="playerTarget && target === n" class="tick" />
        </button>
      </section>
      <section class="console">
        <div class="bar">
          <button class="mine" @click="show('identity')">
            <div class="card-art" :style="roleStyle(t.role)" />
            {{ seat }} 号 · {{ roles[t.role][0] }}<Eye />
          </button>
          <div class="row tools">
            <button class="tool" title="私人笔记" aria-label="私人笔记" @click="show('notebook')">
              <NotebookPen />
            </button>
            <template v-if="!t.winner">
              <button
                class="tool"
                :title="paused ? '继续' : '暂停'"
                :aria-label="paused ? '继续' : '暂停'"
                @click="togglePause"
              >
                <Play v-if="paused" /><Pause v-else />
              </button>
              <button
                class="tool"
                :disabled="!spoken"
                title="跳过这句"
                aria-label="跳过这句"
                @click="silence"
              >
                <SkipForward />
              </button>
              <button
                class="tool"
                :class="{ lit: instant }"
                :disabled="ready"
                :aria-pressed="instant"
                title="跳过播报到下次行动或结算，仍消耗 Codex 对局额度"
                aria-label="快进"
                @click="toggleSpeed"
              >
                <FastForward />
              </button>
            </template>
            <button v-else class="tool" @click="show('review')"><ScrollText />复盘</button>
          </div>
        </div>
        <div class="tabs">
          <button
            v-for="tabName in ['全部', '发言', '票型', '私密']"
            :class="{ current: tabName === tab }"
            @click="tab = tabName"
          >
            {{ tabName }}</button
          ><span
            >{{ mode === 'codex' ? 'Codex' : '练习' }} · {{ size }} 人{{ sheriff ? '有警' : '无警' }}</span
          >
        </div>
        <div
          class="flow"
          :class="{ quiet: t.day === 1 && t.phase === 'night' && shown.length <= 1 && tab === '全部' }"
        >
          <div class="scroll" ref="log" @scroll="scrollCheck" role="log">
            <div v-if="!shown.length" class="empty">暂无{{ tab }}记录</div>
            <div v-for="(e, i) in shown" :key="tab + i" class="line" :class="[e.kind, { now: isActive(e) }]">
              <div
                v-if="e.kind === 'speech' || (e.kind === 'wolf' && e.seat)"
                class="portrait"
                :style="portrait(e.seat)"
              />
              <div>
                <div class="by" v-if="e.kind !== 'judge'">
                  <LockKeyhole v-if="e.kind === 'private' || e.kind === 'wolf'" />{{ source(e) }}
                  <small>第 {{ e.day }} 天</small>
                  <button @click="replay(e)" aria-label="重听" title="重听"><Volume2 /></button>
                </div>
                <p>{{ e.text }}</p>
              </div>
            </div>
          </div>
          <button v-if="unseen" class="latest" @click="scrollToEnd">回到最新 <ChevronDown /></button>
        </div>
        <div class="dock">
          <div class="row between" v-if="error">
            <p class="danger">{{ error }}</p>
            <button class="gold" @click="retry">重试</button>
          </div>
          <div class="row between" v-else-if="paused">
            <span>对局已暂停</span><button class="gold" @click="togglePause"><Play />继续</button>
          </div>
          <div class="row between" v-else-if="spoken">
            <span class="gold-text row"
              ><AudioLines />{{ source(spoken) }} · {{ audio ? '正在播报' : '正在发言' }}</span
            ><button @click="silence" class="plain">跳过<SkipForward /></button>
          </div>
          <div v-else-if="busy" class="row between">
            <span class="row muted"
              ><LoaderCircle class="spin" />
              {{
                t.speaker
                  ? t.speaker + ' 号正在思考'
                  : t.phase === 'night'
                    ? '夜间行动中'
                    : '等待其他玩家行动'
              }}{{ progress > 1 ? ' · ' + progress + ' 秒' : '' }}</span
            >
            <span class="small" v-if="instant">快进中</span
            ><span class="small" v-else-if="mode === 'codex' && progress > 8">等待 Codex</span>
          </div>
          <div v-else-if="t.winner" class="row between">
            <strong>{{ won }}</strong
            ><button class="gold" @click="show('review')">查看复盘</button>
          </div>
          <template v-else-if="p">
            <div class="prompt">
              <strong>{{ titles[p.kind] }}</strong
              ><span>{{ instruction(p) }}</span>
            </div>
            <div v-if="writing" class="writer">
              <button
                class="mic"
                :title="listening ? '结束录音' : '点击开麦'"
                :aria-label="listening ? '结束录音' : '开麦'"
                :class="{ recording: listening }"
                @click="toggleMic"
              >
                <AudioLines v-if="listening" /><Mic v-else />
              </button>
              <textarea
                v-model="text"
                rows="2"
                :readonly="listening"
                maxlength="500"
                :placeholder="listening ? '正在听，说「过麦」直接发送…' : '开麦或输入发言，回车发送'"
                aria-label="发言"
                @keydown.enter.exact.prevent="!$event.isComposing && sendText()"
              ></textarea>
              <button class="gold" :disabled="listening" @click="sendText">
                <Send v-if="text" />{{ text ? '发送' : '过麦' }}
              </button>
            </div>
            <div v-if="writing" class="row between small">
              <span>{{
                listening ? '再次点麦克风停止录音，检查后发送' : '空格开麦 · 句末说“过麦”可直接发送'
              }}</span>
              <button
                v-if="p.explode && !actionName"
                class="danger"
                :disabled="listening"
                @click="choose({ explode: true })"
              >
                自爆</button
              ><span v-else>{{ text.length }}/500</span>
            </div>
            <div v-else class="choices">
              <button
                class="plain choice-mic"
                :class="{ recording: listening }"
                aria-label="语音操作"
                title="说出选项，听到复述后单独说确认"
                @click="toggleMic"
              >
                <AudioLines v-if="listening" /><Mic v-else />
              </button>
              <button
                class="plain"
                v-if="p.save"
                :class="{ picked: draft && 'save' in draft }"
                @click="choose({ save: true })"
              >
                救 {{ p.save }} 号
              </button>
              <button
                v-for="n in p.targets"
                class="plain"
                :key="n"
                :class="{ picked: n === target }"
                @click="choose({ target: n })"
              >
                {{ playerTarget && n ? n + '号' : caption(p, n) }}
              </button>
            </div>
            <div class="choice-status small" v-if="!writing && (listening || heard)">
              {{ listening ? '听取中 · ' : ''
              }}{{ heard || (actionName ? '请单独说“确认”或“取消”' : hint(p)) }}
            </div>
            <div v-if="actionName" class="row confirm">
              <button class="plain" @click="choose()">取消</button
              ><button class="gold" @click="submit(draft)">确认{{ actionName }}</button>
            </div>
          </template>
          <div v-else class="row muted">
            <Moon />{{ isOut ? '你已出局，正在观战' : instant ? '快进中' : '等待法官' }}
          </div>
        </div>
      </section>
    </main>
    <dialog
      ref="dialog"
      :class="overlay"
      aria-labelledby="dialogtitle"
      @cancel.prevent="exitModal"
      @click.self="
        (e) => {
          const b = dialog!.getBoundingClientRect()
          if (e.clientX < b.left || e.clientX > b.right || e.clientY < b.top || e.clientY > b.bottom)
            exitModal()
        }
      "
    >
      <button
        class="tool close"
        v-if="overlay !== 'identity' || revealed"
        aria-label="关闭"
        @click="exitModal"
      >
        <X />
      </button>
      <div v-if="overlay === 'identity' && t" class="identity-content center">
        <div class="kicker"><i />你的身份<i /></div>
        <div class="card-art my-card" :style="roleStyle(t.role)" />
        <h2 id="dialogtitle">{{ seat }} 号 · {{ roles[t.role][0] }}</h2>
        <div v-if="t.role === 'wolf'" class="danger">
          狼队友　{{
            t.wolves
              .filter((s) => s !== seat)
              .map((n) => n + '号')
              .join('、')
          }}
        </div>
        <p>{{ roles[t.role][1] }}</p>
        <button class="gold wide" @click="accept">
          {{ revealed || t.turn ? '继续游戏' : '确认身份' }}<ArrowRight />
        </button>
      </div>
      <template v-else-if="overlay === 'settings'">
        <h2 id="dialogtitle">声音与设置</h2>
        <div class="setting">
          法官和玩家语音播报<button
            role="switch"
            aria-label="语音播报"
            :aria-checked="audio"
            @click="toggleSound"
          ></button>
        </div>
        <div class="setting">
          轮到我时自动开麦<button
            role="switch"
            aria-label="自动开麦"
            :aria-checked="handsFree"
            @click="handsFree = !handsFree"
          ></button>
        </div>
        <p class="small">
          仅在本页前台、轮到你时开启。发言以“过麦”结束。投票和技能说出选项，听到复述后单独说“确认”或“取消”。自爆需手动操作。
        </p>
        <div class="setting">
          播放速度
          <select v-model="rate" aria-label="播放速度">
            <option v-for="n in [0.85, 1, 1.1, 1.25, 1.5, 1.75, 2]" :value="n">{{ n }} ×</option>
          </select>
          <button class="plain" :disabled="listening" @click="testAudio"><Volume2 />试听</button>
        </div>
        <div class="setting">
          语音输入
          <select v-model="local" :disabled="listening" aria-label="语音输入">
            <option :value="true" :disabled="!status?.asr || !recorder.canListen">
              本地中文识别{{ status?.asr ? '' : ' · 未安装' }}
            </option>
            <option :value="false" :disabled="!voice.canListen">
              浏览器识别{{ voice.canListen ? '' : ' · 不支持' }}
            </option>
          </select>
        </div>
        <div class="setting">
          <span class="small sample" role="status">{{
            sample || (listening ? '正在听，请试说一句话…' : '试麦内容仅在此处显示')
          }}</span>
          <button class="plain" @click="tryMic">
            <MicOff v-if="listening" /><Mic v-else />{{ listening ? '停止' : '试麦' }}
          </button>
        </div>
        <a class="mic-test-link" href="/mic.html" target="_blank" rel="noopener" @click="silence">
          <AudioLines /> 检测麦克风音量与回放 <ChevronRight />
        </a>
        <p class="muted">
          开麦时浏览器会请求麦克风权限。本地识别只在这台 Mac
          处理录音。浏览器识别可能将音频发送至其在线服务。不同座位使用系统中文音色与音调组合。
        </p>
        <p class="muted">
          Codex 对局会将各座位可见的文字交给已登录的 Codex
          处理。每次行动均占用额度，遇到限流可暂停重试。离线练习使用规则玩家。
        </p>
        <button class="plain wide" @click="accept">完成</button>
      </template>
      <template v-else-if="overlay === 'rules'">
        <h2 id="dialogtitle">游戏规则</h2>
        <div class="muted">
          {{ size }} 人局 · {{ size / 3 }} 狼 · {{ size / 3 }} 民 · {{ size / 3 }} 神 ·
          {{ sheriff ? '有警长' : '无警长' }}
        </div>
        <div v-for="r in pack" class="role-row">
          <div class="card-art" :style="roleStyle(r)" />
          <p>
            <strong>{{ roles[r][0] }}</strong
            >　{{ roles[r][1] }}
          </p>
        </div>
        <div v-for="[head, body] in guide" class="rule">
          <h3>{{ head }}</h3>
          <p>{{ body }}</p>
        </div>
        <button class="gold wide" @click="accept">知道了</button>
      </template>
      <template v-else-if="overlay === 'exit'">
        <h2 id="dialogtitle">返回大厅？</h2>
        <p>离开后，本局的身份、发言记录和私人笔记将清空。想稍后继续，可以暂停并保留当前页面。</p>
        <div class="row confirm">
          <button class="plain" @click="accept">继续游戏</button
          ><button class="gold" @click="closeTable">离开对局</button>
        </div>
      </template>
      <template v-else-if="overlay === 'player' && t">
        <div class="row">
          <div class="portrait big" :style="portrait(active)" />
          <h2 id="dialogtitle">{{ title(active) }}</h2>
        </div>
        <div v-if="!t.winner && seat !== active" class="choices">
          <button
            v-for="m in markLabels"
            class="plain"
            :class="{ picked: marks[active] === m }"
            @click="pickMark(m)"
          >
            {{ m }}
          </button>
        </div>
        <p v-if="!t.winner && seat !== active" class="small">标记仅自己可见</p>
        <p v-else-if="t.roles">{{ roles[t.roles[active]][0] }} {{ t.players?.[active]?.style }}</p>
        <h3>发言记录</h3>
        <div v-if="!seatLines.length" class="muted">暂无发言</div>
        <p v-for="e in seatLines" class="record">
          <b>第 {{ e.day }} 天 · {{ source(e) }}</b
          >{{ e.text }}
        </p>
      </template>
      <template v-else-if="overlay === 'notebook'">
        <h2 id="dialogtitle">私人笔记</h2>
        <textarea
          rows="5"
          v-model="note"
          maxlength="3000"
          placeholder="记下可疑的发言、查验和票型…"
        ></textarea>
        <span class="small">仅在本页保留，刷新或离开对局会清空。</span>
        <h3>私密记录</h3>
        <div v-if="!privateLines.length" class="muted">暂无私密记录</div>
        <p v-for="e in privateLines" class="record">
          <b>第 {{ e.day }} 天 · {{ source(e) }}</b
          >{{ e.text }}
        </p>
      </template>
      <template v-else-if="overlay === 'review' && t?.roles">
        <div class="kicker"><i />对局复盘<i /></div>
        <h2 id="dialogtitle">{{ won }}</h2>
        <p v-if="t.usage" class="small">
          {{ t.usage.calls }} 次 Codex 决策 · 输入 {{ t.usage.input.toLocaleString() }}（含缓存
          {{ t.usage.cached.toLocaleString() }}） · 输出 {{ t.usage.output.toLocaleString() }} tokens
        </p>
        <div class="review-grid">
          <button
            v-for="n in details"
            @click="selectReview('玩家笔记', n)"
            :class="{ picked: active === n && journalTab === '玩家笔记' }"
          >
            <div class="portrait" :style="portrait(n)" />
            <div>
              {{ n }} 号{{ n === seat ? ' · 我' : ''
              }}<b :class="{ danger: t.roles[n] === 'wolf' }">{{ roles[t.roles[n]][0] }}</b>
            </div>
          </button>
        </div>
        <div class="tabs">
          <button
            v-for="name in ['全局记录', '玩家笔记', '票型']"
            :class="{ current: name === journalTab }"
            @click="selectReview(name)"
          >
            {{ name }}
          </button>
        </div>
        <div class="review-log" :key="journalTab + active">
          <template v-if="journalTab === '玩家笔记'">
            <h3>{{ active }} 号 · {{ t.players?.[active]?.style || '我' }}</h3>
            <p v-if="active === seat">{{ note || '没有私人笔记' }}</p>
            <p v-for="memo in t.players?.[active]?.notes" class="record">{{ memo }}</p>
          </template>
          <template v-else>
            <div v-if="journalTab === '票型' && !t.review?.some((e) => e.kind === 'vote')" class="empty">
              本局没有投票
            </div>
            <p
              v-for="e in t.review?.filter((e) => journalTab !== '票型' || e.kind === 'vote')"
              class="record"
            >
              <b>第 {{ e.day }} 天 · {{ source(e) }}</b
              >{{ e.text }}
            </p>
          </template>
        </div>
        <div class="row confirm">
          <button @click="exportGame" class="plain">导出复盘</button
          ><button @click="closeTable" class="gold">返回大厅</button>
        </div>
      </template>
      <div v-if="toast" role="status" class="toast">{{ toast }}</div>
    </dialog>
    <div v-if="toast && !overlay" role="status" class="toast">{{ toast }}</div>
  </div>
</template>
