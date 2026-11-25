const { Worker, isMainThread, parentPort, workerData } = require("node:worker_threads");

const sab = new SharedArrayBuffer(8);
const view = new Int32Array(sab);

function run() {
  const w = new Worker(__filename, { workerData: { sab } });
  w.postMessage({ cmd: "add", by: 1 });
  w.on("message", (m) => {
    Atomics.add(view, 0, m.delta);
  });
  return w;
}

function local() {
  // Atomics on a non-shared array: must NOT be treated as cross-thread state.
  const a = new Int32Array(new ArrayBuffer(4));
  return Atomics.load(a, 0);
}

if (!isMainThread) {
  const { sab: s } = workerData;
  const v = new Int32Array(s);
  parentPort.on("message", (m) => {
    if (m.cmd === "add") {
      const n = Atomics.add(v, 0, m.by);
      parentPort.postMessage({ delta: n });
    } else if (m.cmd === "wait") {
      Atomics.wait(v, 1, 0, 100);
    }
  });
}

module.exports = { run, local, view };
