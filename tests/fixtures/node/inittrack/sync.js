/** R1/R2 ground truth: a variant entry pair, a zero divisor, and the negatives. */
class Sync {
  est;
  freq = 0;
  clock;
  limit = 5;
  tag;
  count;
  static count = 0;
  static total = 0;
  saved;
  /** Field arrows run on call, not at construction: their writes are not baseline. */
  handler = () => {
    this.saved = 0;
  };
  prepared;
  /** IIFEs run at construction: their writes join the baseline. */
  ready = (() => {
    this.prepared = true;
    return true;
  })();

  constructor() {
    this.est = 1;
    this.clock = 0;
  }

  connect() {
    this.est = 2;
    this.freq = 3;
    this.clock = 4;
  }

  connect_file() {
    this.est = 2;
    this.freq = 3;
  }

  getClock() {
    return this.clock + this.est;
  }

  /** Same write asymmetry as connect/connect_file, but not a variant pair: silent. */
  loadAll() {
    this.est = 5;
    this.freq = 6;
    this.clock = 7;
  }

  storeSome() {
    this.est = 5;
    this.freq = 6;
  }

  /** Writes only through this-calls; almost-variant name, but no underscore: silent. */
  connectAll() {
    this.connect();
    this.connect_file();
  }

  tick() {
    return 100 / this.freq;
  }

  setFreq(f) {
    this.freq = f;
  }

  /** Non-zero default: divided and set, but never zero, so no R2. */
  use() {
    return 100 / this.limit;
  }

  setLimit(l) {
    this.limit = l;
  }

  /** A local shadowing the field: neither a write nor a read of it. */
  shadow() {
    const freq = 3;
    return freq + 1;
  }

  /** Destructuring binds a local: the bare name is not a field read. */
  observe() {
    const { est } = this;
    return est + 1;
  }

  /** Callbacks in methods walk inline; the baseline skips them. */
  tick2() {
    [1].forEach(() => {
      this.est = 9;
    });
  }

  readCount() {
    return this.count + 1;
  }

  static readStatic() {
    return this.count;
  }

  static reset() {
    Sync.total = 0;
  }
}
