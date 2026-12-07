// Revive paths: teardown followed by redrive, with and without completion.
function connect (client) {
  client.up = true
}

function revive (client) {
  client.ctx.destroy(new Error('stale'))
  if (client.link) {
    connect(client)
  }
}

function reviveClean (client) {
  client.ctx.destroy(new Error('stale'), () => {})
  if (client.link) {
    connect(client)
  }
}

function halt (client) {
  client.ctx.destroy(new Error('halt'))
}

function quench (client, done) {
  client.ctx.destroy(new Error('warm'), done)
  connect(client)
}

module.exports = { revive, reviveClean, halt, quench }

// Vocabulary boundaries and new-calls: ConnectionError is not a connect redrive; a
// constructor that names a redrive verb is not one.
function Dispatch () {
  this.ready = true
}

function ConnectionError (why) {
  this.why = why
}

function reviveError (client) {
  client.ctx.destroy(new Error('stale'))
  ConnectionError('link')
}

function reviveNew (client) {
  client.ctx.destroy(new Error('stale'))
  new Dispatch()
}

function reviveAfterNew (client) {
  client.ctx.destroy(new Error('stale'))
  new Dispatch()
  connect(client)
}

module.exports.reviveError = reviveError
module.exports.reviveNew = reviveNew
module.exports.reviveAfterNew = reviveAfterNew

// A method call on a parameter receiver is counted, never rowed, so this redrive is missed
// (disclosed ceiling).
function cycle (client) {
  client.ctx.destroy(new Error('stale'))
  client.resume()
}

module.exports.cycle = cycle
