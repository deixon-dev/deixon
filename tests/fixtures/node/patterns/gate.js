// Gate callbacks: two event handlers sharing one teardown, plus fan-out twins.
function releaseGate (gate) {
  gate.closed = true
}

function onOpen (gate) {
  releaseGate(gate)
}

function onShut (gate) {
  releaseGate(gate)
}

function wireGate (gate) {
  gate.on('open', onOpen)
  gate.on('shut', onShut)
}

function releaseLane (dock) {
  dock.free = true
}

function releasePump (dock) {
  dock.free = true
}

function onDockA (dock) {
  releaseLane(dock)
}

function onDockB (dock) {
  releasePump(dock)
}

function wireDock (dock) {
  dock.on('a', onDockA)
  dock.on('b', onDockB)
}

function soloCallback (solo) {
  releaseGate(solo)
}

function wireSolo (solo) {
  solo.on('only', soloCallback)
}

module.exports = { wireGate, wireDock, wireSolo }

// One callback of a pair reaches the teardown; sharing needs two (silent).
function releaseVault (vault) {
  vault.free = true
}

function onVaultA (vault) {
  releaseVault(vault)
}

function onVaultB (vault) {
  vault.note = true
}

function wireVault (vault) {
  vault.on('a', onVaultA)
  vault.on('b', onVaultB)
}

module.exports.wireVault = wireVault
