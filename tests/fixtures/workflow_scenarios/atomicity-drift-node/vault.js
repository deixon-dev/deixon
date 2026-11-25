let bal = 0;
let open = true;
const MAX = 2;

function deposit() {
  if (bal < MAX) {
    bal += 1;
  }
}

async function withdraw() {
  const n = bal;
  await audit(n);
  if (bal > 0) {
    bal = n - 1;
  }
}

function query() {
  if (open) {
    return bal;
  }
}

async function audit(n) {
  return n;
}

module.exports = { deposit, withdraw, query };
