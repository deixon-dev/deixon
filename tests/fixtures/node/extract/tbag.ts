// Node: typed container + Int.
export class TBag {
  private items: string[] = [];
  private n: number = 0;
  add(x: string): void { this.items.push(x); }
  has(x: string): boolean { return this.items.includes(x); }
  bump(by: number): void { this.n += by; }
  read(): boolean { return this.n > 0; }
  clear(): void { this.items = []; }   // wholesale rebind: a stub
  late(by: number = 1): void { this.n += by; }   // defaulted param: out (Python parity)
}
