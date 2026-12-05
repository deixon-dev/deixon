const kOpen = Symbol('open')
const K = 'items'
export const EK = 'ex'

class C {
  m (Symbol) {
    return this[Symbol.for('d')]
  }
}

class D {
  readBoth () {
    return [this[kOpen], this['symbol:bare:kOpen']]
  }
}

class B {
  constructor () {
    const K = 'zzz'
    this[K] = 1
  }
}

class E {
  readExported () {
    return this[EK]
  }
}

class F {
  readInline () {
    return this[Symbol.for('live')]
  }
}

const m = {}

function readK (i) {
  return m[i]['k']
}

module.exports = { C, D, B, E, readK }
