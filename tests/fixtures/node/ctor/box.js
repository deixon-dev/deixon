export const ns = {};
ns.utils = {};
ns.utils.helper = async function(tag) {
  await tick();
  this.tag = tag;
};
ns.utils.read = function() {
  return this.tag;
};
ns.utils.clear = async function() {
  await tick();
  this.tag = null;
};
