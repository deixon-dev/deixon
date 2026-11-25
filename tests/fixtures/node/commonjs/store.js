module.exports = class Store {
  constructor() { this.items = []; }
  put(x) { this.items.push(x); }
  get(i) { return this.items[i]; }
};
