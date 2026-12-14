// Runs on the browser audio thread. Only a bounded mono block is held here.
// Each block is transferred to the local recognizer. Output remains silent.
class DictationInput extends AudioWorkletProcessor {
  constructor() {
    super();
    this.samples = new Float32Array(2048);
    this.size = 0;
    this.ended = false;
    this.port.onmessage = ({ data }) => {
      if (data !== 'flush' || this.ended) return;
      this.ended = true;
      this.deliver();
      this.port.postMessage(null);
    };
  }

  deliver() {
    if (!this.size) return;
    const block = this.samples.subarray(0, this.size);
    this.port.postMessage(block, [block.buffer]);
    this.samples = new Float32Array(2048);
    this.size = 0;
  }

  process(inputs) {
    if (this.ended) return false;
    const channel = inputs[0]?.[0];
    if (channel) {
      for (let i = 0; i < channel.length; i++) {
        // The Vosk WASM recognizer expects signed PCM amplitudes in float samples.
        this.samples[this.size++] = Math.max(-32768, Math.min(32767, channel[i] * 32768));
        if (this.size === this.samples.length) this.deliver();
      }
    }
    return true;
  }
}

registerProcessor('psl-dictation-input', DictationInput);
