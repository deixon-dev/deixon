import net from 'node:net';

export class Pool {
  constructor(n) { this.n = n; this.open = true; }
  close() { this.open = false; }
  destroy() { this.open = false; }
  size() { return this.n; }
}
export function createPool(n) { return new Pool(n); }
function shutdownHelper() {}

const srv = net.createServer(() => {});
srv.listen(0);
process.on('SIGTERM', () => srv.close());

class Internal {
  close() { this.shut = true; }
}
function close() {}
