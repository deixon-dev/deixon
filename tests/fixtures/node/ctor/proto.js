export function Pool(limit) {
  if (!(this instanceof Pool)) {
    return new Pool(limit);
  }
  this.limit = limit;
  this.free = [];
}
Pool.prototype.acquire = async function() {
  await tick();
  return this.free.pop();
};
Pool.prototype.release = async function(item) {
  await tick();
  this.free.push(item);
};
Pool.prototype.watch = function() {
  setTimeout(() => {
    if (this.free.length === 0) {
      refill(this);
    }
  }, 50);
};
Pool.prototype.restock = function(items) {
  for (const item of items) {
    this.free.push(item);
  }
};
export const shared = new Pool(3);
Pool.version = function() {
  return this.tag;
};
