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
