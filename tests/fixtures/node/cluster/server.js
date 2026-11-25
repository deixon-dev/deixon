const cluster = require("node:cluster");
const { fork } = require("node:child_process");

let jobs = 0;

function serve() {
  if (cluster.isPrimary) {
    const w = cluster.fork({ ROLE: "job" });
    w.on("message", (m) => {
      if (m.done) {
        jobs += 1;
      }
    });
    w.send({ start: true });
  } else {
    process.on("message", (m) => {
      if (m.start && process.send) {
        process.send({ done: true });
      }
    });
  }
}

function spawnOne(script) {
  const c = fork(script, { silent: true });
  c.on("message", (m) => {
    jobs += m.n || 0;
  });
  return c;
}

module.exports = { serve, spawnOne };
