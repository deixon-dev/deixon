export function total(items) {
  let sum = 0;
  items.forEach(item => { sum += item; });
  return sum;
}
export function now() {
  const t = Date.now();
  return (() => t)();
}
const TAG = "bench";
setTimeout(() => {
  console.log(TAG);
}, 10);
