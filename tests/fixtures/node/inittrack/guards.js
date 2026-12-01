/** R2 ground truth: one open division fires; guarded, &&-guarded and set-first do not. */
class Guards {
  rate;
  size = 0;
  band = 0;

  constructor() {
    this.rate = 0;
  }

  load(r) {
    this.rate = r;
    this.size = r;
    this.band = r;
  }

  speed() {
    return 100 / this.rate;
  }

  guarded() {
    if (this.rate !== 0) {
      return 100 / this.rate;
    }
    return 0;
  }

  andGuarded() {
    if (this.size > 0 && 100 / this.size > 1) {
      return 1;
    }
    return 0;
  }

  setFirst() {
    this.band = 5;
    return 100 / this.band;
  }
}
