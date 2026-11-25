export function shapes(x, items) {
  let total = 0;
  if (x > 0) {
    total += x;
  } else if (x < 0) {
    total -= x;
  } else {
    total += 1;
  }
  while (total < 100) {
    total += 1;
  }
  for (let i = 0; i < 3; i++) {
    total += i;
  }
  for (const item of items) {
    total += item;
  }
  for (const k in items) {
    total += 1;
  }
  const label = total > 10
    ? "big"
    : "small";
  const flat = total > 1 ? 2 : 3;
  switch (total) {
    case 1:
      total += 10;
      break;
    case 2:
    case 3:
      total += 20;
      break;
    default:
      total += 30;
  }
  do {
    total -= 1;
  } while (total > 200);
  try {
    total += risky();
  } catch (e) {
    total = 0;
  }
  if (total < 0) return -1;
  return total;
}
export function exits(v) {
  if (v == null) return 0;
  if (v < 0) {
    throw new Error("neg");
  }
  let acc = v;
  for (let i = 0; i < v; i++) {
    if (i > 10) continue;
    if (i > 20) break;
    acc += i;
  }
  return acc;
}
if (globalThis.ready) console.log("up");
