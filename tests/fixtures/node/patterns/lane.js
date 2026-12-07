// Lane dispatcher: lanes carry jobs; each lane emits lifecycle events.
function finishLane (lane) {
  releaseLane(lane)
}

function upgradeLane (lane) {
  resumeLane(lane)
}

function releaseLane (lane) {
  lane.jobs = null
}

function resumeLane (lane) {
  lane.paused = false
}

function openLane (lane) {
  lane.on('close', finishLane)
  lane.once('close', upgradeLane)
}

function severLane (lane) {
  lane.off('close', finishLane)
}

function closeDuct (duct) {
  duct.shut = true
}

function openDuct (duct) {
  duct.on('shut', closeDuct)
  duct.on('leak', closeDuct)
}

function unlinkDuct (duct) {
  duct.off('shut', closeDuct)
}

function endPipe (pipe) {
  pipe.done = true
}

function openPipe (pipe) {
  pipe.on('end', endPipe)
}

function haltA (flume) {
  flume.a = true
}

function haltB (flume) {
  flume.b = true
}

function openFlume (flume) {
  flume.on('halt', haltA)
  flume.once('halt', haltB)
}

function resetFlume (flume) {
  flume.off('halt', haltA)
  flume.removeAllListeners('halt')
}

function dropA (chute) {
  chute.a = true
}

function dropB (chute) {
  chute.b = true
}

function openChute (chute) {
  chute.on('drop', dropA)
  chute.once('drop', dropB)
}

function trimChute (chute, which) {
  chute.off('drop', dropA)
  chute.off('drop', which)
}

module.exports = { openLane, severLane, openDuct, unlinkDuct, openPipe, openFlume, resetFlume, openChute, trimChute }

// A group with every handler removed (silent), and a one-handler group fully removed (silent).
function sealA (hatch) {
  hatch.a = true
}

function sealB (hatch) {
  hatch.b = true
}

function openHatch (hatch) {
  hatch.on('seal', sealA)
  hatch.on('seal', sealB)
}

function closeHatch (hatch) {
  hatch.off('seal', sealA)
  hatch.off('seal', sealB)
}

function shutPipe (pipe) {
  pipe.off('end', endPipe)
}

// Non-literal event names are a disclosed ceiling: a variable name forms no event row and a
// template literal forms an unnamed row, so neither can join a removal group.
function openValve (valve, seat) {
  valve.on(seat, sealA)
  valve.on(`hatch`, sealB)
}

module.exports.openHatch = openHatch
module.exports.closeHatch = closeHatch
module.exports.shutPipe = shutPipe
module.exports.openValve = openValve

// One registered handler and a removal naming a different one: the group-size guard keeps
// this quiet instead of reading the stray removal as "leftover handler".
function openLatch (latch) {
  latch.on('bolt', sealA)
}

function releaseLatch (latch) {
  latch.off('bolt', sealB)
}

module.exports.openLatch = openLatch
module.exports.releaseLatch = releaseLatch

// Method calls on a parameter receiver resolve "unresolved" and are counted, never rowed,
// so the sibling teardown they would evidence is missed (disclosed ceiling).
function looseA (slot) {
  slot.close()
}

function looseB (slot) {
  slot.close()
}

function wireLoose (em) {
  em.on('left', looseA)
  em.on('right', looseB)
}

module.exports.wireLoose = wireLoose
