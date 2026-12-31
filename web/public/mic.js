'use strict'
const el = (id) => document.getElementById(id)
const button = el('record'),
  play = el('play'),
  erase = el('clear'),
  select = el('device')
const state = el('state'),
  tip = el('tip'),
  result = el('result'),
  time = el('time')
const RATE = 16000,
  LIMIT = 10 * RATE
let active,
  recording,
  output,
  pending,
  requestId = 0

function meter(value) {
  const ratio = Math.round(Math.min(1, Math.max(0, (20 * Math.log10(value || 1e-7) + 60) / 60)) * 100)
  el('fill').style.clipPath = 'inset(0 ' + (100 - ratio) + '% 0 0)'
  el('level').setAttribute('aria-valuenow', String(ratio))
}
async function devices() {
  if (!navigator.mediaDevices?.enumerateDevices) return
  try {
    const chosen = select.value
    const list = (await navigator.mediaDevices.enumerateDevices()).filter(
      (d) => d.kind === 'audioinput' && d.deviceId && d.label,
    )
    const name = list.find((d) => d.deviceId === 'default')?.label
    select.replaceChildren(new Option(name || '系统默认麦克风', ''))
    for (const d of list) if (d.deviceId !== 'default') select.add(new Option(d.label, d.deviceId))
    if (list.some((d) => d.deviceId === chosen)) select.value = chosen
  } catch {}
}

function stopPlayback() {
  if (output) {
    const old = output
    output = undefined
    void old.close()
  }
  play.textContent = '回放录音'
}
function clearRecording() {
  requestId++
  pending?.abort()
  pending = undefined
  stopPlayback()
  recording = undefined
  result.textContent = ''
  erase.hidden = true
  play.disabled = true
  play.textContent = '回放录音'
  time.textContent = '0.0 / 10 秒'
  state.textContent = '等待试麦'
  button.textContent = '开始试麦'
  tip.textContent = '说话时观察音量条。停止后点「回放录音」听听是否清楚。'
  meter(0)
}
async function recognize(samples) {
  const id = requestId
  const task = new AbortController()
  pending = task
  const timer = setTimeout(() => task.abort(), 12000)
  result.textContent = '正在本机识别…'
  try {
    const res = await fetch('/api/asr', {
      method: 'POST',
      headers: { 'Content-Type': 'application/octet-stream' },
      body: samples,
      signal: task.signal,
    })
    if (!res.ok) throw Error()
    const { text } = await res.json()
    if (id !== requestId) return
    result.textContent = text ? '识别到「' + text + '」' : '没听清中文，请回放核对，或靠近麦克风再试。'
    if (text) state.textContent = '已收到声音并识别出中文'
  } catch {
    if (id === requestId) result.textContent = '本地中文识别暂不可用，仍可回放检查录音。'
  } finally {
    clearTimeout(timer)
    if (pending === task) pending = undefined
  }
}
function finish(test, error, keep = true) {
  if (active !== test) return
  active = undefined
  clearTimeout(test.limit)
  test.node?.port.close()
  test.node?.disconnect()
  test.stream?.getTracks().forEach((track) => track.stop())
  if (test.context) void test.context.close()
  button.classList.remove('live')
  button.textContent = '重新试麦'
  select.disabled = false
  meter(0)
  if (error || !keep || test.n < RATE / 4) {
    state.textContent = error ? '未完成试麦' : '已停止'
    tip.textContent = error || '请在允许权限后说一两句话，再停止。'
    return
  }
  recording = test.data.slice(0, test.n)
  erase.hidden = false
  play.disabled = false
  if (test.loud < 5) {
    state.textContent = '没有检测到清晰的输入'
    tip.textContent = '检查麦克风是否静音，或在上方更换输入设备，再靠近麦克风说话。'
  } else {
    state.textContent = '已录到声音'
    tip.textContent =
      test.clip / test.n > 0.004
        ? '声音可能失真，请稍微离远一点再试。'
        : test.max < 0.024
          ? '声音偏小，请靠近麦克风或调高系统输入音量。'
          : '音量条已响应。点「回放录音」确认人声是否清楚。'
    void recognize(recording)
  }
}
async function start() {
  clearRecording()
  if (!navigator.mediaDevices?.getUserMedia || !window.AudioWorkletNode) {
    state.textContent = '当前浏览器不支持录音'
    tip.textContent = '请用 Chrome 打开本机地址。'
    return
  }
  const test = { data: new Int16Array(LIMIT), n: 0, loud: 0, max: 0, clip: 0 }
  active = test
  button.textContent = '取消试麦'
  select.disabled = true
  state.textContent = '等待麦克风权限'
  tip.textContent = '请在浏览器提示中允许使用麦克风。'
  try {
    const context = new AudioContext()
    test.context = context
    const options = { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true }
    if (select.value) options.deviceId = { exact: select.value }
    await Promise.all([
      context.resume(),
      context.audioWorklet.addModule('/capture.js'),
      navigator.mediaDevices.getUserMedia({ audio: options }).then((stream) => {
        if (active !== test) stream.getTracks().forEach((track) => track.stop())
        else test.stream = stream
      }),
    ])
    if (active !== test) return
    void devices()
    const track = test.stream.getAudioTracks()[0]
    track.onended = () => finish(test, '麦克风连接中断，请重新选择设备。')
    const node = new AudioWorkletNode(context, 'werewolf-capture', {
      channelCount: 1,
      channelCountMode: 'explicit',
    })
    test.node = node
    node.onprocessorerror = () => finish(test, '音频处理失败，请刷新后重新试麦。')
    node.port.onmessage = ({ data }) => {
      if (active !== test) return
      const frame = data.subarray(0, LIMIT - test.n)
      test.data.set(frame, test.n)
      test.n += frame.length
      let sum = 0
      for (const v of frame) {
        sum += v * v
        if (Math.abs(v) > 32500) test.clip++
      }
      const rms = Math.sqrt(sum / frame.length) / 32768
      if (rms > 0.0052) test.loud++
      test.max = Math.max(test.max, rms)
      test.display = Math.max(rms, (test.display || 0) * 0.9)
      if (test.n % 1600 === 0) {
        meter(test.display)
        time.textContent = (test.n / RATE).toFixed(1) + ' / 10 秒'
        if (test.loud > 4) state.textContent = '正在录音 · 已检测到声音'
      }
      if (test.n >= LIMIT) finish(test)
    }
    context.createMediaStreamSource(test.stream).connect(node).connect(context.destination)
    button.classList.add('live')
    button.textContent = '停止试麦'
    state.textContent = '正在录音 · 请说话'
    tip.textContent = '正在使用 ' + (track.label || '系统默认麦克风') + '，说完可以提前停止。'
    test.limit = setTimeout(
      () => finish(test, test.n ? undefined : '没有收到音频，请检查系统麦克风权限。'),
      10500,
    )
  } catch (err) {
    const errors = {
      NotAllowedError:
        '请在地址栏的网站设置中允许麦克风，并在 Mac「系统设置 → 隐私与安全性 → 麦克风」中允许浏览器。',
      NotFoundError: '没有检测到麦克风，请接入设备后再试。',
      NotReadableError: '无法读取麦克风，请检查输入设备及其他通话应用。',
      OverconstrainedError: '所选输入设备不可用，请换一个麦克风。',
    }
    finish(test, errors[err.name] || '无法开始录音，请用 Chrome 刷新页面重试。')
    void devices()
  }
}
button.onclick = () => (active ? finish(active) : start())
play.onclick = async () => {
  if (output) return stopPlayback()
  if (!recording || active) return
  try {
    const ctx = new AudioContext()
    output = ctx
    const buffer = ctx.createBuffer(1, recording.length, RATE)
    const channel = buffer.getChannelData(0)
    for (let i = 0; i < recording.length; i++) channel[i] = recording[i] / 32768
    const src = ctx.createBufferSource()
    src.buffer = buffer
    src.connect(ctx.destination)
    src.onended = () => {
      if (output === ctx) stopPlayback()
    }
    await ctx.resume()
    if (output !== ctx) return
    play.textContent = '停止回放'
    src.start()
  } catch {
    stopPlayback()
    tip.textContent = '无法回放，请检查浏览器的声音权限和输出设备。'
  }
}
erase.onclick = clearRecording
select.onchange = clearRecording
document.addEventListener('visibilitychange', () => {
  if (document.hidden) {
    if (active) finish(active, undefined, false)
    stopPlayback()
  }
})
window.addEventListener('pagehide', () => {
  if (active) finish(active, undefined, false)
  clearRecording()
})
navigator.mediaDevices?.addEventListener('devicechange', devices)
void devices()
