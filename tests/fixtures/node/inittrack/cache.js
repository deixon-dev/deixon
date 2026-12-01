/** R3 ground truth: a compared-and-stored cache fires; a compare that never stores does not. */
class Cache {
  values;
  counts;
  target;

  constructor() {
    this.values = [];
    this.counts = [];
    this.target = -1;
  }

  cachem(fresh) {
    if (this.values === fresh) {
      return;
    }
    this.values = fresh;
  }

  peek(f) {
    return this.values === f;
  }

  /** `counts` is compared only through the loop alias `v`: fires via the alias. */
  resync(fresh) {
    for (const v of this.counts) {
      if (v === fresh.length) {
        this.counts = fresh;
      }
    }
  }

  get() {
    return this.values;
  }
}
