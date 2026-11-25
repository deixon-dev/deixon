const {Base} = require("./super_base");
class Sub extends Base {
  run() { return super.method(); }
}
module.exports = {Sub};
