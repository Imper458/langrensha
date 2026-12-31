const sampleRate = 16000
const frameSize = 320
const passCommand = /[，,\s]*[过過]\s*[麦麥卖脉][，、。！？；,.!?;…\s]*$/u

export class Recorder {
  private readonly onError: (msg: string) => void
  private active: { stop(): void; cancel(): void } | undefined

  constructor(onError: (msg: string) => void) {
    this.onError = onError
  }

  get canListen(): boolean {
    return (
      typeof window !== 'undefined' &&
      window.isSecureContext !== false &&
      !!navigator.mediaDevices?.getUserMedia &&
      !!window.AudioContext &&
      !!window.AudioWorkletNode
    )
  }

  listen(
    onResult: (text: string, pass: boolean) => void,
    onEnd: () => void,
    onPhrase?: (text: string) => void,
  ): void {
    this.cancel()
    if (!this.canListen) {
      this.onError('当前浏览器无法录音，请在本机地址或 HTTPS 下打开，或输入文字。')
      onEnd()
      return
    }

    let context: AudioContext | undefined
    let stream: MediaStream | undefined
    let node: AudioWorkletNode | undefined
    let deadline: number
    let request: AbortController | undefined
    let queue = Promise.resolve()
    let stopped = false
    let transcript = ''
    const buffer = new Int16Array(sampleRate * 10)
    let length = 0
    let lastSpeech = 0
    let nextPreview = 2 * sampleRate

    const release = () => {
      window.clearTimeout(deadline)
      node?.port.close()
      node?.disconnect()
      stream?.getTracks().forEach((track) => track.stop())
      if (context) void context.close().catch(() => {})
      context = stream = node = undefined
    }
    const cancel = () => {
      if (this.active !== session) return
      this.active = undefined
      request?.abort()
      release()
      onEnd()
    }

    const send = (final: boolean) => {
      if (!lastSpeech) return
      // Keep only a short tail. Extra silence can suppress the last syllable.
      const body = buffer.slice(0, Math.min(length, lastSpeech + sampleRate * 0.1))
      if (final) {
        length = lastSpeech = 0
        nextPreview = 2 * sampleRate
      }
      // Serialize clips so a late preview can never replace a newer final result.
      queue = queue.then(async () => {
        if (this.active !== session) return
        const controller = new AbortController()
        request = controller
        const timeout = window.setTimeout(() => controller.abort(), 15000)
        try {
          const response = await fetch('/api/asr', {
            method: 'POST',
            headers: { 'Content-Type': 'application/octet-stream' },
            body,
            signal: controller.signal,
          })
          if (!response.ok) throw new Error()
          const result: { text: string } = await response.json()
          if (this.active !== session) return
          const text = transcript + result.text.trim()
          const pass = final && passCommand.test(text)
          if (final) transcript = text
          onResult(pass ? text.replace(passCommand, '').trim() : text, pass)
          if (final) onPhrase?.(text)
          if (pass) cancel()
        } catch {
          if (this.active !== session) return
          this.onError('本地识别失败，可重新开麦、切换到浏览器识别或输入文字。')
          cancel()
        } finally {
          window.clearTimeout(timeout)
          request = undefined
        }
      })
    }
    const stop = () => {
      if (this.active !== session || stopped) return
      stopped = true
      release()
      send(true)
      void queue.then(() => {
        if (this.active !== session) return
        if (!transcript) this.onError('没有听清，请重新开麦或输入文字。')
        cancel()
      })
    }
    const session = { stop, cancel }
    this.active = session

    const capture = (event: MessageEvent<Int16Array>) => {
      if (this.active !== session || stopped) return
      const frame = event.data
      buffer.set(frame, length)
      length += frameSize
      let power = 0
      for (const value of frame) power += value * value
      if (power / frameSize > 170 ** 2) lastSpeech = length
      if (!lastSpeech) {
        // Keep 300 ms of pre-roll so quiet initial consonants are preserved.
        if (length > sampleRate * 0.3) {
          buffer.copyWithin(0, frameSize, length)
          length -= frameSize
        }
        return
      }
      const quiet = (length - lastSpeech) / sampleRate
      if (quiet >= 0.6 || (length >= 5 * sampleRate && quiet >= 0.24) || length >= buffer.length) {
        send(true)
      } else if (length >= nextPreview && !request) {
        send(false)
        nextPreview = length + 2 * sampleRate
      }
    }

    const open = async () => {
      context = new AudioContext()
      await Promise.all([
        context.resume(),
        context.audioWorklet.addModule('/capture.js'),
        navigator.mediaDevices
          .getUserMedia({
            audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true, autoGainControl: true },
          })
          .then((input) => {
            if (this.active !== session || stopped) input.getTracks().forEach((track) => track.stop())
            else stream = input
          }),
      ])
      if (this.active !== session || stopped || !stream) return
      const source = context.createMediaStreamSource(stream)
      node = new AudioWorkletNode(context, 'werewolf-capture', {
        channelCount: 1,
        channelCountMode: 'explicit',
      })
      node.port.onmessage = capture
      node.onprocessorerror = () => {
        if (this.active !== session || stopped) return
        this.onError('音频处理已中断，请重新开麦。')
        cancel()
      }
      source.connect(node).connect(context.destination)
      stream.getAudioTracks().forEach((track) => {
        track.onended = stop
      })
      deadline = window.setTimeout(stop, 90_000)
    }
    void open().catch((error) => {
      if (this.active !== session || stopped) return
      this.onError(
        error?.name === 'NotAllowedError'
          ? '请在系统和浏览器中允许使用麦克风，或改用文字发言。'
          : '无法开始本地录音，请检查麦克风，或改用文字发言。',
      )
      cancel()
    })
  }

  stop(): void {
    this.active?.stop()
  }
  cancel(): void {
    this.active?.cancel()
  }
  destroy(): void {
    this.cancel()
  }
}
