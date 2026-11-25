// Nothing but a #field: the skeleton refuses (with the omit note).
export class TEmpty {
  #x: number = 0;
  get(): number { return this.#x; }
}
