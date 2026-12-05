import type { SourceLink } from "../types.ts";

function excluded(file: string, pattern: string) {
  // Exclusions name a file or a complete directory subtree.
  return pattern.endsWith("/**")
    ? file.startsWith(pattern.slice(0, -2))
    : file === pattern;
}

export function externalSourceLink(
  config: SourceLink | undefined,
  commit: string,
  file: string,
  line: number,
) {
  if (
    !config ||
    typeof config.urlTemplate !== "string" ||
    file.startsWith("@build/") ||
    config.exclude?.some((pattern) => excluded(file, pattern))
  )
    return null;
  const revision = config.revision ?? commit;
  if (
    !config.urlTemplate.includes("{path}") ||
    (config.urlTemplate.includes("{revision}") &&
      (!revision || revision === "unknown")) ||
    !Number.isSafeInteger(line) ||
    line < 1
  )
    return null;
  const values: Record<string, string> = {
    revision: encodeURIComponent(revision),
    path: file.split("/").map(encodeURIComponent).join("/"),
    line: String(line),
  };
  const expanded = config.urlTemplate.replace(
    /\{(revision|path|line)\}/g,
    (_, key: string) => values[key],
  );
  if (/[{}]/.test(expanded)) return null;
  try {
    const url = new URL(expanded);
    if (!["https:", "http:"].includes(url.protocol)) return null;
    return { url: url.href, label: config.label || "Open source" };
  } catch {
    return null;
  }
}
