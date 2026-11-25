export function Cache(max) {
  this.max = max;
  this.map = {};
}
Cache.prototype = {
  async get(key) {
    await tick();
    return this.map[key];
  },
  async set(key, value) {
    await tick();
    this.map[key] = value;
  },
  async clear() {
    await tick();
    this.map = {};
  }
};
export const c = new Cache(10);
