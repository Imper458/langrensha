// Capture mono audio at the device's own rate. The worklet averages down to
// 16 kHz and emits 20 ms PCM16 frames. Its silent output avoids mic feedback.
class Capture extends AudioWorkletProcessor {
  constructor() {
    super()
    this.frame = new Int16Array(320)
    this.count = this.sum = this.phase = this.cursor = 0
  }
  process(inputs) {
    const mono = inputs[0][0]
    if (!mono) return true
    for (const value of mono) {
      this.sum += value
      this.count++
      this.phase += 16000
      if (this.phase < sampleRate) continue
      const sample = Math.round(32767 * Math.max(-1, Math.min(1, this.sum / this.count)))
      this.count = this.sum = 0
      while (this.phase >= sampleRate) {
        this.phase -= sampleRate
        this.frame[this.cursor++] = sample
        if (this.cursor === this.frame.length) {
          this.port.postMessage(this.frame, [this.frame.buffer])
          this.frame = new Int16Array(320)
          this.cursor = 0
        }
      }
    }
    return true
  }
}
registerProcessor('werewolf-capture', Capture)
