const { MessageChannel } = require("node:worker_threads");

function relay(port, msg) { port.postMessage(msg); }
function drive(emit, far) {
  const ch2 = new MessageChannel();
  relay(ch2.port1, { t: 0 });
  emit(ch2.port2, { t: 1 });
  far(ch2.port1, { t: 2 });
}
module.exports = {drive};
