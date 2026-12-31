// SpeechRecognition is still prefixed on some browsers and missing from lib.dom.
interface Recognition {
  lang: string
  continuous: boolean
  interimResults: boolean
  onresult: ((event: { results: ArrayLike<{ 0: { transcript: string }; isFinal: boolean }> }) => void) | null
  onerror: ((event: { error: string }) => void) | null
  onend: (() => void) | null
  start(): void
  stop(): void
  abort(): void
}

type RecognitionConstructor = new () => Recognition

function recognitionApi(): RecognitionConstructor | undefined {
  if (typeof window === 'undefined' || window.isSecureContext === false) return
  const browser = window as Window & {
    SpeechRecognition?: RecognitionConstructor
    webkitSpeechRecognition?: RecognitionConstructor
  }
  return browser.SpeechRecognition ?? browser.webkitSpeechRecognition
}

const micErrors: Record<string, string> = {
  'not-allowed': '请在浏览器和系统中允许使用麦克风，或改用文字发言。',
  'service-not-allowed': '浏览器未允许使用语音识别服务，请改用文字发言。',
  'audio-capture': '没有检测到可用麦克风，请检查输入设备。',
  'language-not-supported': '当前识别服务不支持中文，请改用文字发言。',
  'no-speech': '没有听清，请重新开麦或输入文字。',
  network: '无法连接浏览器的语音识别服务，请检查网络或输入文字。',
}

// The judge is seat 0. Distinguish speakers even with just one installed voice.
const profiles = [
  [0.97, 0.97],
  [0.93, 1.02],
  [1.09, 1.06],
  [0.82, 0.98],
  [1.05, 1.01],
  [1.12, 0.95],
  [0.98, 1.0],
  [0.89, 1.08],
  [1.17, 0.97],
  [0.86, 1.04],
  [0.94, 0.93],
  [1.02, 0.92],
  [0.99, 1.09],
] as const

// Prefer local macOS voices that fit the portraits. Never bind a voice to a hidden role.
const preferred = [
  'Tingting',
  'Eddy',
  'Flo',
  'Grandpa',
  'Shelley',
  'Sandy',
  'Reed',
  'Rocko',
  'Meijia',
  'Grandpa',
  'Grandma',
  'Eddy',
  'Flo',
]

// Keep individual utterances short. Some engines stop sending end events on long text.
function phrases(text: string, rate: number): string[] {
  const limit = Math.min(44, Math.ceil(rate * 32))
  const chunks: string[] = []
  let chunk = ''
  for (const ch of text.trim()) {
    const punctuation = /[，、；,;：:\s。！？!?…“”]/u.test(ch)
    const cuttingNumber = /[0-9０-９]$/u.test(chunk) && /[0-9０-９号]/u.test(ch)
    if (
      chunk.length >= limit + 3 ||
      (!punctuation &&
        !cuttingNumber &&
        (chunk.length >= limit ||
          (chunk.length > limit / 3 && /[。！？!?\n]$/u.test(chunk)) ||
          (chunk.length > limit * 0.68 && /[，、；,;：:\s]$/u.test(chunk))))
    ) {
      chunks.push(chunk)
      chunk = ''
    }
    chunk += ch
  }
  if (chunk.trim()) chunks.push(chunk)
  return chunks
}

const passCommand = /[，,\s]*[过過]\s*[麦麥][，、。！？；,.!?;…\s]*$/u

export class Voice {
  private readonly onError: (message: string) => void
  private playback: (() => void) | undefined
  private recording: { stop(): void; cancel(): void } | undefined

  constructor(onError: (message: string) => void) {
    this.onError = onError
    if (this.canSpeak) this.voices() // Start async voice discovery.
  }

  get canSpeak(): boolean {
    return typeof window !== 'undefined' && !!window.speechSynthesis && !!window.SpeechSynthesisUtterance
  }

  get canListen(): boolean {
    return !!recognitionApi()
  }

  private voices(): SpeechSynthesisVoice[] {
    try {
      return window.speechSynthesis.getVoices()
    } catch {
      return []
    }
  }

  async speak(seat: number, text: string, rate: number): Promise<void> {
    this.cancel()
    this.silence()
    if (!text.trim()) return
    if (!this.canSpeak) {
      this.onError('当前浏览器不支持语音播报，请查看文字记录。')
      return
    }

    const synth = window.speechSynthesis
    const voices = this.voices()
      .filter((v) => /^(zh|cmn)([-_]|$)/i.test(v.lang) && !/[-_](HK|MO|yue)\b/i.test(v.lang))
      .sort((a, b) => a.voiceURI.localeCompare(b.voiceURI))
    const local = voices.filter((v) => v.localService)
    const pool = local.length ? local : voices
    const name = preferred[seat]
    const matches = pool.filter((v) => v.name?.startsWith(name))
    const region = seat >= 9 ? 'TW' : 'CN'
    const selected = matches.find((v) => v.lang.endsWith(region)) ?? matches[0] ?? pool[seat % pool.length]
    const [pitch, speed] = profiles[seat] ?? profiles[0]
    const tempo = Math.max(0.55, Math.min(2.25, (Number.isFinite(rate) ? rate : 1) * speed))
    const queue = phrases(text.replaceAll('→弃票', '弃票').replaceAll('→', '投给'), tempo)

    await new Promise<void>((resolve) => {
      let current: SpeechSynthesisUtterance | undefined
      let timeout: number
      const finish = (interrupt: boolean, message?: string) => {
        if (this.playback !== cancel) return
        this.playback = undefined
        window.clearTimeout(timeout)
        if (current) current.onend = current.onerror = null
        resolve()
        if (interrupt) synth.cancel()
        if (message) this.onError(message)
      }
      const cancel = () => finish(true)
      this.playback = cancel
      const next = () => {
        if (this.playback !== cancel) return
        window.clearTimeout(timeout)
        const part = queue.shift()
        if (!part) return finish(false)
        try {
          const line = new window.SpeechSynthesisUtterance(part)
          current = line
          if (selected) line.voice = selected
          line.lang = selected?.lang || 'zh-CN'
          line.pitch = pitch
          line.rate = tempo
          line.onend = () => {
            if (current === line) next()
          }
          line.onerror = (event) => {
            if (current !== line) return
            finish(
              true,
              event.error === 'not-allowed'
                ? '浏览器限制自动播放，请点击开启语音。'
                : '播报失败，请检查系统中文语音包或查看文字记录。',
            )
          }
          timeout = window.setTimeout(
            () => finish(true, '语音播放超时，已跳过本条。'),
            5000 + (450 * part.length) / tempo,
          )
          synth.speak(line)
        } catch {
          finish(true, '无法启动语音播报，请查看文字记录。')
        }
      }
      next()
    })
  }

  silence(): void {
    this.playback?.()
  }

  listen(
    onResult: (text: string, pass: boolean) => void,
    onEnd: () => void,
    onPhrase?: (text: string) => void,
  ): void {
    this.silence()
    this.cancel()
    const Recognizer = recognitionApi()
    if (!Recognizer) {
      this.onError('语音识别需要本机地址或 HTTPS 及支持的浏览器，也可以输入文字。')
      onEnd()
      return
    }

    let mic: Recognition
    try {
      mic = new Recognizer()
    } catch {
      this.onError('无法打开语音识别，请检查麦克风权限或输入文字。')
      onEnd()
      return
    }

    let stopping = false
    let timeout: number
    const finish = (abort: boolean) => {
      if (this.recording !== session) return
      this.recording = undefined
      window.clearTimeout(timeout)
      mic.onresult = mic.onend = mic.onerror = null
      if (abort) {
        try {
          mic.abort()
        } catch {
          /* Already closed by the browser. */
        }
      }
      onEnd()
    }
    const session = {
      cancel: () => finish(true),
      stop: () => {
        if (stopping) return
        stopping = true
        // stop() can deliver a corrected final transcript asynchronously.
        timeout = window.setTimeout(session.cancel, 2500)
        try {
          mic.stop()
        } catch {
          session.cancel()
        }
      },
    }
    this.recording = session
    mic.lang = 'zh-CN'
    mic.continuous = true
    mic.interimResults = true
    mic.onresult = (event) => {
      if (this.recording !== session) return
      // Each result list replaces earlier interim hypotheses for this session.
      const results = Array.from(event.results)
      const text = results
        .map((r) => r[0].transcript)
        .join('')
        .trim()
      const pass = results.every((r) => r.isFinal) && passCommand.test(text)
      onResult(pass ? text.replace(passCommand, '').trim() : text, pass)
      if (results.every((r) => r.isFinal)) onPhrase?.(text)
      if (pass) session.cancel()
    }
    mic.onerror = (event) => {
      if (this.recording !== session) return
      if (event.error !== 'aborted') {
        this.onError(micErrors[event.error] ?? '语音识别中断，请重试或改用文字发言。')
      }
      finish(false)
    }
    mic.onend = () => finish(false)
    try {
      mic.start()
    } catch {
      this.onError('无法启动语音识别，请检查麦克风权限或输入文字。')
      session.cancel()
    }
  }

  stop(): void {
    this.recording?.stop()
  }

  cancel(): void {
    this.recording?.cancel()
  }

  destroy(): void {
    this.silence()
    this.cancel()
  }
}
