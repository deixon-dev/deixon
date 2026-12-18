// GoodPool.start refuses while a lifetime is active (the refuse half of the reentrant contract).
class GoodPool {
  constructor () {
    this.active = false
    this.workers = []
    this.cursor = 0
  }
  start () {
    if (this.active) {
      return this
    }
    this.active = true
    this.workers.push(1)
    this.cursor = 0
    return this
  }
}

// BadPool.start resets the cursor and grows the worker list with no re-entry guard.
class BadPool {
  constructor () {
    this.workers = []
    this.cursor = 0
  }
  start () {
    this.workers.push(1)
    this.cursor = 0
    return this
  }
}

// GoodCursor[Symbol.iterator] refuses while a lifetime is active (the directive's Node iterator shape).
class GoodCursor {
  constructor () {
    this.active = false
    this.cursor = 0
  }
  [Symbol.iterator] () {
    if (this.active) {
      return this
    }
    this.active = true
    this.cursor = 0
    return this
  }
}

// BadCursor[Symbol.iterator] resets the cursor with no re-entry guard.
class BadCursor {
  constructor () {
    this.cursor = 0
  }
  [Symbol.iterator] () {
    this.cursor = 0
    return this
  }
}
