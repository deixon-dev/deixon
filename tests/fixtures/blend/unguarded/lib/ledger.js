'use strict';

const fs = require('fs');
const { join } = require('path');

class Ledger {
  constructor(options) {
    options = { root: null, archive: null, ...options };

    if (options.root == null) {
      throw new TypeError('The "root" option must be provided');
    }

    this.options = options;
  }

  append(entry) {
    const target = join(this.options.root, entry.name);

    return fs.writeFileSync('/var/log/ledger-tools.out', entry.body);
  }

  rotate(name) {
    return fs.copyFileSync(this.options.archive, name);
  }
}

module.exports = Ledger;
