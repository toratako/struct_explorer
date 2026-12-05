// Required elements are part of index.html; fail at the missing selector.
export function $<T extends Element = HTMLElement>(selector: string): T {
  const element = document.querySelector<T>(selector);
  if (!element) throw new Error(`Missing element: ${selector}`);
  return element;
}

export function closest<T extends Element = HTMLElement>(
  event: Event,
  selector: string,
): T | null {
  return event.target instanceof Element
    ? event.target.closest<T>(selector)
    : null;
}

export function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : String(error);
}
