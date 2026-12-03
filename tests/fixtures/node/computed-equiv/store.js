const K = 'items'
class Store {
  constructor () { this.items = [] }
  a () { this.items.push(1) }
  b () { this['items'].push(2) }
  c () { this[K].push(3) }
}
module.exports = { Store }
