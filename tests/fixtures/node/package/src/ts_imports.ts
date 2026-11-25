import eq = require("./dep");
import aliased = Ns.Sub;
export = handler;
function handler() { return [eq.val, aliased]; }
namespace Ns { export const Sub = 1; }
