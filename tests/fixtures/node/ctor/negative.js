export function helper() {
  return this.value;
}
const C = {};
C.prototype.m = function() {
  return this.x;
};
console.log(this);
