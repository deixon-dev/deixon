const kOpen = Symbol('open')
const kQueue = Symbol('queue')
class Pool {
  constructor () { this[kOpen] = 0; this[kQueue] = [] }
  acquire () { const n = this[kOpen]; this[kOpen] = n + 1 }
  release () { this[kOpen] -= 1; if (this[kOpen] === 0) { this.drain() } }
  enqueue (job) { this[kQueue].push(job); this[kOpen]++ }
  drain () { let job; while ((job = this[kQueue].shift()) !== undefined) { job() } }
  [Symbol.for('dispatch')] (job) { this[kQueue].push(job) }
  [Symbol.for('flush')] () { this[kQueue].length = 0 }
}
function onClose (session) { session[kOpen] -= 1; if (session[kOpen] === 0) { session.close() } }
function onTimeout (session) { session[kOpen] -= 1; if (session[kOpen] === 0) { session.close() } }
module.exports = { Pool, onClose, onTimeout }
