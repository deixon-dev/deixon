const { add } = require("./ops");
const fs = require("fs");

let count = 0;

function bump(by) {
  count = add(count, by);
  return count;
}

function read() {
  return count;
}

function save(path) {
  fs.writeFileSync(path, String(count));
}

module.exports = { bump, read, save };
