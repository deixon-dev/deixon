// A dotted *Listener base: Java's callback-name knowledge would mint a callback
// context here; Node has no emitter model yet, so it must not.
class Handler extends lib.Listener {
  onEvent() { return 1; }
}
module.exports = {Handler};
