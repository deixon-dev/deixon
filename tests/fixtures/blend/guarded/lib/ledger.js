'use strict';

const fs = require('fs');
const { join } = require('path');

class Ledger {
  constructor(options) {
    options = { root: null, archive: null, ...options };

    if (options.root == null) {
      throw new TypeError('The "root" option must be provided');
    }

    if (options.archive != null && !options.archive.startsWith('/')) {
      throw new TypeError('The "archive" option must be an absolute path');
    }

    this.options = options;
  }

  append(entry) {
    const target = join(this.options.root, entry.name);

    if (!target.startsWith(this.options.root + '/')) {
      throw new Error('refusing to write outside the anchored root');
    }

    return fs.writeFileSync(target, entry.body);
  }

  rotate(name) {
    return fs.copyFileSync(this.options.archive, name);
  }
}

module.exports = Ledger;
