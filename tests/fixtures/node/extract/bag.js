// Node: untyped container + omitted scalar (n has no item access).
class Bag {
  constructor() { this.items = []; this.n = 0; }
  add(x) { this.items.push(x); }
  has(x) { return this.items.includes(x); }
  slot(k) { return this.items[k]; }   // subscript read: item-via for inference; single non-bool return, a stub
  bump(by) { this.n += by; }          // n is omitted (untyped): a stub
  clear() { this.items = []; }        // wholesale rebind: a stub
}
module.exports = {Bag};
