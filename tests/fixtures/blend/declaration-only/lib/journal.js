'use strict';

class Journal {
  constructor(options) {
    this.options = { root: null, ...options };
  }
}

module.exports = Journal;
