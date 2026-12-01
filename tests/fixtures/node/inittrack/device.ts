/** R2 ground truth on TypeScript: parameter properties join the baseline. */
export class Device {
  private label: string;
  private retries = 0;

  constructor(
    private id: number,
    readonly kind = "s",
    name: string,
  ) {
    this.label = name;
  }

  reset(n: number) {
    this.retries = n;
  }

  ratio() {
    return 100 / this.retries;
  }

  describe() {
    return this.label + this.kind;
  }
}
