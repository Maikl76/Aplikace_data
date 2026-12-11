/*
 * Asistentka – hlas: zpracování zvuku z mikrofonu mimo hlavní vlákno (AudioWorklet).
 * Jen sbírá vzorky do bloků a předává je stránce; kdy někdo mluví, pozná až
 * static/js/asistentka-hlas.js. Nic neukládá a nikam neposílá.
 */
class AsistMikrofon extends AudioWorkletProcessor {
  constructor() {
    super();
    this.block = new Float32Array(2048);
    this.filled = 0;
  }

  process(inputs) {
    var input = inputs[0] && inputs[0][0];
    if (input) {
      for (var i = 0; i < input.length; i++) {
        this.block[this.filled++] = input[i];
        if (this.filled === this.block.length) {
          this.port.postMessage(this.block.slice(0));
          this.filled = 0;
        }
      }
    }
    return true;
  }
}

registerProcessor("asist-mikrofon", AsistMikrofon);
