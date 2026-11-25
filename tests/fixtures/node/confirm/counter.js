let total = 0;

async function bump() {
  const t = total;
  await tick();
  total = t + 1;
}

function tick() {
  return Promise.resolve();
}

function read() {
  return total;
}

module.exports = { bump, read };
