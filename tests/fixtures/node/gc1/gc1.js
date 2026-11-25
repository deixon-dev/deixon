export class Sender {
  constructor() { this.closed = false; this.sent = null; }
  send(m) {
    if (!this.closed) {
      this.sent = m;
    }
  }
}
export class Svc {
  constructor() { this.ready = true; this.count = 0; }
  run() {
    if (this.ready) {
      this.count = this.count + 1;
    }
  }
  pathA() { this.run(); }
  pathB() {
    this.ready = false;
    this.run();
  }
}
export class Pool {
  constructor() { this.secure = true; this.sock = null; }
  open() {
    if (this.secure) {
      this.sock = 1;
    }
  }
  run() {
    if (!this.secure) {
      this.open();
    }
  }
}
export class Pool2 {
  constructor() { this.flag = true; this.out = null; }
  go() {
    if (this.flag) {
      this.out = 1;
    }
  }
  run() {
    if (this.flag) {
      this.go();
    }
  }
}
const CLOSED = 2;
export class Svc2 {
  #mode = 0;
  constructor() { this.n = 0; }
  run() {
    if (this.#mode === CLOSED) return;
    this.n = this.n + 1;
  }
  pathA() { this.run(); }
  pathB() {
    this.shut();
    this.run();
  }
  shut() {
    this.#mode = CLOSED;
  }
}
export class Sealer {
  constructor() { this.closed = false; this.sent = null; }
  seal(m) {
    if (!this.closed) {
      this.closed = true;
      this.sent = m;
    }
  }
}
export let shared = false;
export class Locals {
  constructor() { this.flag = false; this.out = null; }
  go() {
    let flag = true;
    if (flag) {
      this.out = 1;
    }
  }
  useShared() {
    if (shared) {
      this.out = 2;
    }
  }
}
