const { Worker } = require("node:worker_threads");

class Pool {
  constructor() {
    this.buf = new SharedArrayBuffer(16);
    this.view = new Int32Array(this.buf);
    this.worker = new Worker(__filename);
    this.plain = 0;
  }
  add(i, v) { return Atomics.add(this.view, i, v); }
  load(i) { return Atomics.load(this.view, i); }
  post(m) { this.worker.postMessage(m); }
  local(i) { return Atomics.load(this.plain, i); }
}
module.exports = {Pool};
