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
