export interface Sink {
  write(chunk: string): void;
}

export class Counter {
  private n: number = 0;
  readonly name: string;

  constructor(name: string) {
    this.name = name;
  }

  bump(by: number = 1): number {
    this.n += by;
    return this.n;
  }

  read(): number {
    return this.n;
  }
}

export class NamedCounter extends Counter {
  private sink: Sink | null = null;

  attach(s: Sink): void {
    this.sink = s;
  }

  bump(by: number = 1): number {
    const v = super.bump(by);
    this.sink?.write(String(v));
    return v;
  }
}

export function makeCounter(name: string): Counter {
  return new Counter(name);
}
