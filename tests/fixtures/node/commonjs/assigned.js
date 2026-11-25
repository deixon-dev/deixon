const Pool = class {
  constructor() { this.free = []; }
  take() { return this.free.pop(); }
};
exports.Helper = class Helper {
  run() { return 1; }
};
module.exports.Store = class {
  get(k) { return this[k]; }
};
