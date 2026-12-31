import { test } from 'node:test'
import assert from 'node:assert/strict'
import { Voice } from '../web/src/voice.ts'
import { Recorder } from '../web/src/recorder.ts'

function setup(t) {
  const lines = [],
    notes = [],
    results = [],
    timers = new Set()
  let mic,
    ended = 0,
    silenced = 0
  class Recognizer {
    start() {
      mic = this
    }
    stop() {
      this.stopped = true
    }
    abort() {
      this.aborted = true
    }
    emit(...parts) {
      this.onresult?.({ results: parts.map(([transcript, isFinal]) => ({ 0: { transcript }, isFinal })) })
    }
  }
  globalThis.window = {
    webkitSpeechRecognition: Recognizer,
    SpeechSynthesisUtterance: class {
      constructor(text) {
        this.text = text
      }
    },
    speechSynthesis: {
      getVoices: () => [
        { lang: 'en-US', voiceURI: '0', localService: true },
        { lang: 'zh-CN', voiceURI: '1', localService: true },
      ],
      speak(line) {
        lines.push(line)
      },
      cancel() {
        silenced++
      },
    },
    setTimeout(fn) {
      timers.add(fn)
      return fn
    },
    clearTimeout(fn) {
      timers.delete(fn)
    },
  }
  const voice = new Voice((message) => notes.push(message))
  t.after(() => {
    voice.destroy()
    delete globalThis.window
    assert.equal(timers.size, 0)
  })
  return {
    voice,
    lines,
    notes,
    results,
    get ended() {
      return ended
    },
    get silenced() {
      return silenced
    },
    listen() {
      voice.listen(
        (...args) => results.push(args),
        () => ended++,
      )
      return mic
    },
    expire() {
      for (const fn of [...timers]) fn()
    },
  }
}

test('Interim recognition replaces earlier text. Only a final trailing 过麦 passes.', (t) => {
  const s = setup(t),
    mic = s.listen()
  assert.equal(mic.lang, 'zh-CN')
  assert.ok(mic.continuous && mic.interimResults)
  mic.emit(['我想过麦', false])
  mic.emit(['我想过麦的事，', true], ['再说句', false])
  mic.emit(['我想过麦的事，', true], ['再说一句。过 麦！', true])
  assert.deepEqual(s.results, [
    ['我想过麦', false],
    ['我想过麦的事，再说句', false],
    ['我想过麦的事，再说一句。', true],
  ])
  assert.ok(mic.aborted)
  assert.equal(s.ended, 1)
})

test('stop flushes final data, cancellation ignores stale results and late end events', (t) => {
  const s = setup(t),
    mic = s.listen()
  s.voice.stop()
  assert.ok(mic.stopped)
  assert.equal(s.ended, 0)
  mic.emit(['我怀疑3号。', true])
  mic.onend()
  assert.equal(s.ended, 1)
  const next = s.listen(),
    { onend, onresult } = next
  s.voice.cancel()
  s.listen()
  onresult({ results: [{ 0: { transcript: '无效' }, isFinal: true }] })
  onend()
  assert.deepEqual(s.results, [['我怀疑3号。', false]])
  assert.equal(s.ended, 2)
  s.voice.stop()
  s.expire()
  assert.equal(s.ended, 3)
})

test('long speech plays sequentially with fixed per-seat voices and audible vote targets', async (t) => {
  const s = setup(t)
  const text = '我认同这位玩家的意见，建议后面的几位再补充具体的理由。'.repeat(12)
  const done = s.voice.speak(2, text, 1)
  assert.equal(s.lines.length, 1)
  for (const line of s.lines) line.onend()
  await done
  assert.ok(s.lines.length > 1)
  assert.equal(s.lines.map((l) => l.text).join(''), text)
  assert.ok(s.lines.every((l) => l.lang === 'zh-CN' && l.pitch === s.lines[0].pitch))
  const vote = s.voice.speak(0, '1号→2号，2号→弃票。', 1)
  const judge = s.lines.at(-1)
  assert.notEqual(judge.pitch, s.lines[0].pitch)
  assert.equal(judge.text, '1号投给2号，2号弃票。')
  judge.onend()
  await vote
})

test('microphone and playback exclude each other, failed playback never stalls the game', async (t) => {
  const s = setup(t)
  const original = s.voice.speak(0, '天亮了。', 1)
  const mic = s.listen()
  await original
  assert.equal(s.silenced, 1)
  const next = s.voice.speak(1, '我是1号。', 1)
  assert.ok(mic.aborted)
  s.expire()
  await next
  assert.match(s.notes[0], /超时/)
  const denied = s.voice.speak(1, '请发言。', 1)
  s.lines.at(-1).onerror({ error: 'not-allowed' })
  await denied
  assert.match(s.notes[1], /限制自动播放/)
})

test('permission and compatibility problems preserve text-only play', async (t) => {
  const s = setup(t)
  const mic = s.listen()
  mic.onerror({ error: 'not-allowed' })
  assert.match(s.notes[0], /麦克风/)
  window.isSecureContext = false
  window.speechSynthesis = undefined
  assert.equal(s.voice.canListen, false)
  assert.equal(s.voice.canSpeak, false)
  s.listen()
  assert.equal(s.ended, 2)
  await s.voice.speak(1, '请发言。', 1)
  assert.equal(s.notes.length, 3)
})

function setupRecorder(t, recognize) {
  let port,
    ended = 0,
    released = 0
  const results = [],
    notes = []
  const pass = () => new Promise((resolve) => setImmediate(resolve))
  const track = {
    stop() {
      released++
    },
  }
  globalThis.window = globalThis
  globalThis.AudioContext = class {
    audioWorklet = { addModule: async () => {} }
    async resume() {}
    async close() {}
    createMediaStreamSource() {
      return { connect: (node) => node }
    }
  }
  globalThis.AudioWorkletNode = class {
    constructor() {
      this.port = port = { close() {} }
    }
    connect() {}
    disconnect() {}
  }
  navigator.mediaDevices = {
    getUserMedia: async () => ({ getTracks: () => [track], getAudioTracks: () => [track] }),
  }
  t.mock.method(globalThis, 'fetch', async (url, options) => {
    assert.equal(url, '/api/asr')
    assert.equal(options.headers['Content-Type'], 'application/octet-stream')
    assert.ok(options.body instanceof Int16Array)
    const text = await recognize(options)
    return Response.json({ text })
  })
  const mic = new Recorder((message) => notes.push(message))
  t.after(() => {
    mic.destroy()
    delete navigator.mediaDevices
    delete globalThis.AudioContext
    delete globalThis.AudioWorkletNode
    delete globalThis.window
  })
  return {
    mic,
    notes,
    results,
    pass,
    get ended() {
      return ended
    },
    get released() {
      return released
    },
    async listen() {
      mic.listen(
        (...args) => results.push(args),
        () => ended++,
      )
      await pass()
    },
    emit(frames, amplitude = 900) {
      for (let i = 0; i < frames; i++) port.onmessage({ data: new Int16Array(320).fill(amplitude) })
    },
  }
}

test('local transcription previews, commits a clause, then passes on the final command', async (t) => {
  const answers = ['我先过麦', '我先说两句', '我投3号过麦']
  const s = setupRecorder(t, () => answers.shift())
  await s.listen()
  s.emit(100)
  await s.pass()
  assert.deepEqual(s.results, [['我先过麦', false]])
  s.emit(30, 0)
  await s.pass()
  s.emit(45)
  s.emit(30, 0)
  await s.pass()
  assert.deepEqual(s.results.at(-1), ['我先说两句我投3号', true])
  assert.equal(s.ended, 1)
  assert.equal(s.released, 1)
  assert.deepEqual(s.notes, [])
})

test('local recognition flushes on stop and ignores an old request after cancellation', async (t) => {
  let resolve
  const s = setupRecorder(
    t,
    () =>
      new Promise((done) => {
        resolve = done
      }),
  )
  await s.listen()
  s.emit(20)
  s.mic.stop()
  await s.pass()
  assert.equal(s.released, 1)
  resolve('我怀疑1号')
  await s.pass()
  await s.listen()
  s.emit(100)
  await s.pass()
  s.mic.cancel()
  resolve('不能提交过麦')
  await s.pass()
  assert.equal(s.ended, 2)
  assert.equal(s.released, 2)
  assert.deepEqual(s.results, [['我怀疑1号', false]])
})
