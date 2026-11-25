const { MessageChannel } = require("node:worker_threads");

function emit(port, msg) { port.postMessage(msg); }
function uncalled(port, msg) { port.postMessage(msg); }
function far(port, msg) { port.postMessage(msg); }
function bulk({ port, msg }) { port.postMessage(msg); }
function main() {
  const ch = new MessageChannel();
  emit(ch.port1, { t: 1 });
  bulk({ port: ch.port2, msg: { t: 2 } });
  ch.port2.on("message", (m) => m);
}
module.exports = {main};
