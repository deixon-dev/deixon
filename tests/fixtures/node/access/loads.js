// member/subscript load shapes: nesting, call heads, dotted module members, `?.`.
const m = [[1]];
const users = [{name: "a"}];
const callbacks = [() => 1];
const cache = {size: 0, limit: 0};
const key = "k";
function readAll(i) {
  const a = m[i][0];          // attr + item + item
  const n = users[i].name;    // attr + item, no duplicate
  callbacks[0](i);            // attr + item; the call itself unresolvable
  const s = cache.limit;      // base + dotted member
  const v = m[key];           // attr + item + index load
  const o1 = cache?.limit;    // base + dotted through ?.
  const o2 = m?.[i];          // attr + item through ?.
  const z = cache.size;       // .size reads the container (no dotted state)
  const w = users.length;     // .length reads the container (no dotted state)
  return [a, n, s, v, o1, o2, z, w];
}
class Slots {
  constructor() { this.slots = []; }
  put(k, v) { this.slots[k] = v; }   // read attr + write item
  get(k) { return this.slots[k]; }   // read attr + read item
}
module.exports = {readAll, Slots};
