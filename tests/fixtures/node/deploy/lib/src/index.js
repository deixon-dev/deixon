export class Pool {
  constructor(size) { this.size = size; this.open = true; }
  close() { this.open = false; }
}
export function createPool(size) { return new Pool(size); }
