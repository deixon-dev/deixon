let usage = 0;
let workers = [];

function submit(job) {
  usage += 1;
  workers.push(job);
}

function prune() {
  setTimeout(() => {
    if (usage === 0) { workers.pop(); }
  }, 100);
}

function interval() {
  setInterval(function tick() {
    usage = workers.length;
  }, 50);
}

module.exports = {submit, prune, interval};
