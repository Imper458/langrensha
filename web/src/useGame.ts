import { computed, ref, watch, onMounted, onBeforeUnmount, nextTick } from 'vue'
import { parseCommand, hint } from './commands'
import { Voice } from './voice'
import { Recorder } from './recorder'
import { type Action, type Table, type Line, titles, caption, instruction } from './rules'

const storageKey = 'moon-table'
const sleep = (ms: number) => new Promise<void>((r) => setTimeout(r, ms))
export function useGame() {
  const status = ref<{ codex: boolean; asr: boolean }>()
  const mode = ref<Table['mode']>('codex')
  const size = ref(12),
    sheriff = ref(true),
    seat = ref(6)
  const table = ref<Table>()
  let randomSeat = false
  const key = ref(sessionStorage.getItem(storageKey) || '')
  const overlay = ref(''),
    active = ref(0),
    text = ref(''),
    audio = ref(true)
  const local = ref(true),
    rate = ref(1.1),
    paused = ref(false),
    instant = ref(false)
  const spoken = ref<Line>(),
    listening = ref(false),
    busy = ref(false),
    progress = ref(0)
  const error = ref(''),
    toast = ref(''),
    draft = ref<Action>(),
    revealed = ref(false)
  const marks = ref<Record<number, string>>({})
  const note = ref('')
  const handsFree = ref(false),
    heard = ref('')
  let promptedTurn = -1
  const sample = ref('')
  function tryMic() {
    if (listening.value) {
      input.value.stop()
      return
    }
    silence()
    sample.value = ''
    listening.value = true
    input.value.listen(
      (part, pass) => {
        sample.value = part + (pass ? '（过麦）' : '')
      },
      () => (listening.value = false),
    )
  }
  const isOut = computed(() => table.value && !table.value.alive.includes(table.value.seat))
  const prompt = computed(() => table.value?.prompt)
  const writing = computed(() => !!prompt.value && prompt.value.targets.length === 0)
  const playerTarget = computed(
    () => !!prompt.value && !writing.value && !['run', 'withdraw', 'direction'].includes(prompt.value.kind),
  )
  const actionName = computed(() => {
    const a = draft.value
    if (!a || !prompt.value) return ''
    if ('save' in a) return '救' + prompt.value.save + '号'
    if ('explode' in a) return '自爆并结束白天'
    return 'target' in a ? caption(prompt.value, a.target) : ''
  })
  let noticeId = 0,
    epoch = 0,
    started = 0,
    timer = 0,
    skipId = 0,
    pumping = false,
    resumeAction: Action | undefined
  let lines: Line[] = []
  function notify(msg: string) {
    toast.value = msg
    clearTimeout(noticeId)
    noticeId = window.setTimeout(() => (toast.value = ''), 4800)
  }
  const voice = new Voice(notify)
  const recorder = new Recorder(notify)
  const input = computed(() => (status.value?.asr && local.value ? recorder : voice))
  const ready = computed(
    () => !!prompt.value && !busy.value && !paused.value && !error.value && !spoken.value,
  )
  function silence() {
    skipId++
    voice.silence()
  }
  function stopMic() {
    recorder.cancel()
    voice.cancel()
    listening.value = false
  }
  async function announce(message: string, auto: boolean) {
    const id = skipId
    const turn = table.value?.turn
    if (audio.value && voice.canSpeak) await voice.speak(0, message, rate.value)
    if (!auto) return
    await sleep(320)
    if (
      id === skipId &&
      turn === table.value?.turn &&
      !listening.value &&
      !document.hidden &&
      ready.value &&
      !overlay.value
    )
      toggleMic()
  }
  function spokenChoice(phrase: string) {
    const p = prompt.value
    if (!p || !ready.value || overlay.value || !listening.value || writing.value) return
    stopMic()
    const command = parseCommand(p, phrase)
    heard.value = phrase
    if (command === 'confirm' && draft.value) {
      void submit(draft.value)
      return
    }
    if (command === 'cancel') {
      draft.value = undefined
      void announce('已取消。' + hint(p), handsFree.value)
    } else if (command && command !== 'confirm') {
      draft.value = command
      void announce('你选择了' + actionName.value + '。请单独说确认，或者取消。', true)
    } else {
      draft.value = undefined
      notify('没有识别到明确操作。' + hint(p))
      void announce('请重说。' + hint(p), handsFree.value)
    }
  }
  function toggleMic() {
    if (listening.value) {
      if (writing.value) input.value.stop()
      else stopMic()
      return
    }
    if (!ready.value || overlay.value) return
    silence()
    listening.value = true
    const ended = () => {
      listening.value = false
    }
    if (!writing.value) {
      heard.value = ''
      input.value.listen((part) => (heard.value = part), ended, spokenChoice)
      return
    }
    const old = text.value
    input.value.listen((part, pass) => {
      text.value = (old + part).slice(0, 500)
      if (pass && (old + part).length <= 500 && !paused.value && !overlay.value) {
        stopMic()
        sendText()
      } else if ((old + part).length > 500) {
        stopMic()
        notify('已达到 500 字，请检查后发送。')
      }
    }, ended)
  }
  function onBackground() {
    if (document.hidden) {
      if (listening.value) stopMic()
      if (!spoken.value) silence()
    }
  }
  async function api<T>(path: string, body?: object): Promise<T> {
    const response = await fetch('/api/' + path, {
      method: body ? 'POST' : 'GET',
      headers: { 'X-Table': key.value, 'X-Moon': 'play', 'Content-Type': 'application/json' },
      body: body ? JSON.stringify(body) : undefined,
    })
    const data = await response.json()
    if (!response.ok) {
      if (response.status === 410) sessionStorage.removeItem(storageKey)
      throw new Error(typeof data.detail === 'string' ? data.detail : '操作未完成，请重试。')
    }
    return data
  }
  function failure(e: unknown) {
    return e instanceof TypeError
      ? '连接中断，请检查本机游戏服务后重试。'
      : e instanceof Error
        ? e.message
        : '请重试。'
  }
  async function check() {
    try {
      status.value = await api<{ asr: boolean; codex: boolean }>('status')
      if (!status.value.asr || !recorder.canListen) local.value = false
      error.value = ''
    } catch (e) {
      error.value = failure(e)
    }
  }
  function setSize(n: number) {
    size.value = n
    sheriff.value = n === 12
    if (seat.value > n) seat.value = 6
  }
  function enter(v: Table) {
    table.value = v
    size.value = v.size
    seat.value = v.seat
    sheriff.value = v.sheriff_enabled
    mode.value = v.mode
    error.value = ''
    paused.value = false
    instant.value = false
    revealed.value = !!v.winner
    overlay.value = v.winner ? 'review' : 'identity'
    lines = v.turn === 0 ? v.events.slice() : []
    draft.value = undefined
    text.value = ''
    resumeAction = undefined
    marks.value = {}
    note.value = ''
    heard.value = ''
    promptedTurn = -1
  }
  function setBusy(value: boolean) {
    busy.value = value
    progress.value = 0
    started = Date.now()
  }
  async function start() {
    if (busy.value) return
    error.value = ''
    setBusy(true)
    try {
      randomSeat = seat.value === 0
      const data = await api<{ key: string; state: Table }>('deal', {
        size: size.value,
        seat: seat.value,
        sheriff: sheriff.value,
        mode: mode.value,
      })
      key.value = data.key
      sessionStorage.setItem(storageKey, key.value)
      enter(data.state)
    } catch (e) {
      error.value = failure(e)
    } finally {
      setBusy(false)
    }
  }
  async function leave() {
    epoch++
    const pending = api('leave', {}).catch(() => null)
    silence()
    stopMic()
    sessionStorage.removeItem(storageKey)
    key.value = ''
    table.value = undefined
    error.value = ''
    overlay.value = ''
    lines = []
    paused.value = false
    revealed.value = false
    spoken.value = undefined
    instant.value = false
    pumping = false
    setBusy(false)
    if (randomSeat) seat.value = 0
    await pending
  }
  function choose(a?: Action) {
    if (!ready.value) return
    if (!writing.value) {
      stopMic()
      silence()
      heard.value = ''
    }
    draft.value = a
  }
  async function advance(action?: Action) {
    if (!table.value || busy.value || table.value.winner) return
    const id = epoch
    setBusy(true)
    error.value = ''
    resumeAction = action
    const count = table.value.events.length
    try {
      const v = await api<Table>('step', { turn: table.value.turn, action })
      if (id !== epoch) return
      lines.push(...v.events.slice(count))
      table.value = v
      resumeAction = undefined
      draft.value = undefined
      text.value = ''
      heard.value = ''
      if (v.prompt || v.winner) instant.value = false
    } catch (e) {
      if (id === epoch) error.value = failure(e)
    } finally {
      if (id === epoch) setBusy(false)
    }
  }
  function accept() {
    if (overlay.value === 'settings') {
      stopMic()
      sample.value = ''
    }
    if (overlay.value === 'identity') revealed.value = true
    overlay.value = ''
    if (!table.value?.winner && table.value) void nextTick(pump)
  }
  function togglePause() {
    if (listening.value) stopMic()
    paused.value = !paused.value
    if (paused.value) silence()
    else void pump()
  }
  function toggleSound() {
    audio.value = !audio.value
    if (!audio.value) silence()
  }
  function toggleSpeed() {
    if (ready.value) {
      notify('已轮到你行动，请先完成选择或发言。')
      return
    }
    instant.value = !instant.value
    if (instant.value) {
      silence()
      paused.value = false
      void pump()
    }
  }
  function show(panel: string, n = 0) {
    if (listening.value) stopMic()
    active.value = n
    overlay.value = panel
    silence()
  }
  function sendText() {
    if (!ready.value || !writing.value || listening.value) return
    void submit({ text: text.value.trim() || '过。' })
  }
  async function submit(a?: Action) {
    if (!ready.value || !a || (writing.value && listening.value)) return
    stopMic()
    silence()
    const id = epoch
    await advance(a)
    if (id === epoch) void pump()
  }
  async function retry() {
    if (!table.value) {
      await check()
      return
    }
    error.value = ''
    await advance(resumeAction)
    void pump()
  }
  async function playLine(line: Line) {
    const skip = skipId
    if (instant.value) return
    if (line.seat === table.value?.seat && (line.kind === 'speech' || line.kind === 'wolf')) return
    spoken.value = line
    if (audio.value && voice.canSpeak) {
      const prefix = line.seat && (line.kind === 'speech' || line.kind === 'wolf') ? line.seat + '号，' : ''
      await voice.speak(line.kind === 'private' ? 0 : line.seat, prefix + line.text, rate.value)
    }
    if (!audio.value || !voice.canSpeak) {
      const end = Date.now() + Math.min(3300, 480 + line.text.length * 48) / rate.value
      while (Date.now() < end && skip === skipId) await sleep(70)
    }
    if (skip === skipId) await sleep(120)
    if (spoken.value?.text === line.text) spoken.value = undefined
  }
  // Advance at most one public batch ahead of playback. A human turn is a hard stop.
  async function pump() {
    if (pumping || busy.value || !revealed.value) return
    const id = epoch
    pumping = true
    try {
      while (id === epoch && table.value && !paused.value && !error.value && !overlay.value) {
        const v = table.value
        if (lines.length) {
          const batch = lines.splice(0)
          const speech = async () => {
            for (let i = 0; i < batch.length && id === epoch; i++) {
              if (paused.value || overlay.value) {
                lines.unshift(...batch.slice(i))
                break
              }
              await playLine(batch[i])
            }
          }
          // Only precompute Codex responses. Practice advances in lockstep.
          if (
            v.mode === 'codex' &&
            !v.winner &&
            !v.prompt &&
            batch.some((e) => e.kind === 'speech' || e.kind === 'judge')
          ) {
            await Promise.all([speech(), advance()])
          } else await speech()
        } else if (v.winner) {
          overlay.value = 'review'
          break
        } else if (v.prompt) {
          if (promptedTurn !== v.turn) {
            promptedTurn = v.turn
            const message =
              v.seat +
              '号，' +
              instruction(v.prompt) +
              (!writing.value && handsFree.value ? hint(v.prompt) : '')
            if (!listening.value) void announce(message, handsFree.value)
          }
          break
        } else {
          if (instant.value) await sleep(45)
          if (!paused.value && !overlay.value && id === epoch) await advance()
        }
      }
    } finally {
      if (id === epoch) pumping = false
    }
  }
  async function replay(line: Line) {
    if (listening.value) return
    if (!paused.value && !overlay.value && !table.value?.winner) togglePause()
    silence()
    await voice.speak(line.kind === 'private' ? 0 : line.seat, line.text, rate.value)
  }
  function keypress(e: KeyboardEvent) {
    if (
      e.repeat ||
      e.isComposing ||
      (e.target as HTMLElement)?.closest('input,button,select,textarea,[contenteditable]')
    )
      return
    if (e.code === 'Space' && ready.value && !overlay.value) {
      e.preventDefault()
      toggleMic()
    }
  }
  onMounted(async () => {
    window.addEventListener('keydown', keypress)
    document.addEventListener('visibilitychange', onBackground)
    timer = window.setInterval(() => {
      if (busy.value) progress.value = Math.floor((Date.now() - started) / 1000)
    }, 500)
    setBusy(true)
    await check()
    try {
      if (key.value) enter(await api<Table>('table'))
    } catch (e) {
      notify(failure(e))
      key.value = ''
    } finally {
      setBusy(false)
    }
  })
  watch(overlay, (v, old) => {
    if (!v && old) voice.silence()
  })
  onBeforeUnmount(() => {
    epoch++
    voice.destroy()
    recorder.destroy()
    window.removeEventListener('keydown', keypress)
    document.removeEventListener('visibilitychange', onBackground)
    clearInterval(timer)
    clearTimeout(noticeId)
  })
  return {
    status,
    mode,
    size,
    sheriff,
    seat,
    table,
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
    prompt,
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
    notify,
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
  }
}
