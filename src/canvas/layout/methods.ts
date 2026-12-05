export const layoutMethods = {
  standard: "Standard",
  "network-simplex": "Network Simplex",
  "coffman-graham": "Coffman–Graham",
  "longest-path": "Longest Path",
} as const;

export type LayoutMethod = keyof typeof layoutMethods;
export type AdvancedLayoutMethod = Exclude<LayoutMethod, "standard">;

export function isLayoutMethod(value: unknown): value is LayoutMethod {
  return typeof value === "string" && Object.hasOwn(layoutMethods, value);
}
