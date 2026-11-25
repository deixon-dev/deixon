// #names never reach Alloy (not identifiers): omitted with notes.
export class Vault {
  private items: string[] = [];
  #vault: string[] = [];
  add(x: string): void { this.items.push(x); }
  stash(x: string): void { this.#vault.push(x); }
  #hidden(x: string): string { return x; }
}
