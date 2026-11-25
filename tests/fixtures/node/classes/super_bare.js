// extends an unknown base: super calls cannot resolve (the existence filter).
class Bare extends Missing {
  run() { return super.method(); }
  set(v) { super.x = v; }
}
module.exports = {Bare};
