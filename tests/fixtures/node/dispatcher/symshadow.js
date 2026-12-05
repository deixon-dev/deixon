const Symbol = require('./symbol-shim')

const kS = Symbol('s')

class S {
  readIt () {
    return this[kS]
  }
}

module.exports = { S }
