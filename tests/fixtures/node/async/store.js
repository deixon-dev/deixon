let cache = null;
let pending = 0;

async function fetchIt(key) {
  pending += 1;
  const v = await lookup(key);
  pending -= 1;
  cache = v;
  return v;
}

function lookup(key) {
  return Promise.resolve("v:" + key);
}

function chain(key) {
  pending += 1;
  return lookup(key).then((v) => {
    pending -= 1;
    cache = v;
    return v;
  });
}

function read() {
  return { cache, pending };
}

module.exports = { fetchIt, lookup, chain, read };
