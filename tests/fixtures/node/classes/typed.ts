export class Widget {
  usage(): number { return 0; }
  reset(): void {}
}

export function check(w: Widget): boolean {
  return w.usage() === 0;
}

export function shadowed(console: Widget): boolean {
  return console.usage() === 0;
}

export function untyped(w: any): boolean {
  return w.usage() === 0;
}
