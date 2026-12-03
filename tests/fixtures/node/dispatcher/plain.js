const KEY = 'key'
class Plain {
  constructor () { this.count = 0; this[KEY] = 0 }
  incPlain () { this.count = this.count + 1 }
  incComputed () { this[KEY] = this[KEY] + 1 }
  incCompound () { this.count += 1 }
  incUpdate () { this.count++ }
}
module.exports = { Plain }
