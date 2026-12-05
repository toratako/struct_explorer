import type { LayoutMethod } from "./canvas/layout/methods.ts";

export interface SourceLocation {
  file: string;
  line: number;
  endLine: number;
}

export interface Field {
  id: string;
  name: string;
  type: string;
  canonicalType: string;
  target: string | null;
  targetVariants?: string[];
  relation: "embedded" | "pointer" | "array";
  anonymous: boolean;
  offsetBits: number | null;
  size: number | null;
  sizeBits: number | null;
  bitfield: boolean;
  location: SourceLocation;
  comment: string;
  reserved: boolean;
}

export interface Padding {
  offsetBits: number;
  sizeBits: number;
}

interface RecordBase {
  id: string;
  name: string;
  tag: string;
  aliases: string[];
  anonymous: boolean;
  size: number | null;
  align: number | null;
  location: SourceLocation;
  comment: string;
  fields: Field[];
  padding: Padding[];
  incomplete?: boolean;
}

export type TypeRecord = RecordBase &
  (
    | { kind: "struct" | "union" | "class"; values?: never }
    | {
        kind: "enum";
        values: { name: string; value: number | null; comment: string }[];
      }
  );

export interface Dataset {
  annotations?: ContainerAnnotation[];
  meta: {
    id: string;
    label: string;
    version: string;
    commit: string;
    target: string;
    compilerArgs: string[];
    compiler: string;
    sourceStatus: string;
    compilationDatabase?: string;
    analysisCoverage?: {
      mode: string;
      complete: boolean;
      parsed: number;
      total: number;
      skipped: { file: string; errors: string[] }[];
      excluded: { file: string; reason: string }[];
    };
    referenceCoverage: {
      parsed: number;
      total: number;
      skipped: { file: string; errors: string[] }[];
    };
  };
  records: TypeRecord[];
  references: Record<
    string,
    {
      file: string;
      line: number;
      column: number;
      function: string;
      text: string;
    }[]
  >;
  sources: Record<string, string>;
}

// Curated contents, separate from Field.target (the declared C type).
export interface ContainerAnnotation {
  owner: string;
  field: string;
  target: string;
  evidence: (SourceLocation & { text: string })[];
}

export interface SourceLink {
  urlTemplate: string;
  revision?: string;
  label?: string;
  exclude?: string[];
}

export interface DatasetEntry {
  id: string;
  label: string;
  path: string;
  viewerIndex?: string;
  sourceLink?: SourceLink;
  license?: string;
  plugins?: Record<string, string>;
}

export interface Manifest {
  app?: { name?: string; shortName?: string };
  datasets: DatasetEntry[];
}

export interface Point {
  x: number;
  y: number;
}

export interface Rect extends Point {
  width: number;
  height: number;
}

export interface View extends Point {
  zoom: number;
}

export interface GraphNode extends Point {
  type: string;
}

export interface Edge {
  from: string;
  field: string;
  to: string;
}

export interface Selection {
  type: string;
  field: string | null;
}

export interface Workspace {
  schemaVersion: 1;
  dataset: string;
  commit: string;
  nodes: GraphNode[];
  edges: Edge[];
  zOrder: string[];
  selection: Selection | null;
  view: View;
  expanded: string[];
  showReserved: boolean;
  autoArrange: boolean;
  layoutMethod: LayoutMethod;
}

export type RecordMap = Map<string, TypeRecord>;

export interface InspectorContext {
  data: Dataset;
  records: RecordMap;
  state: Workspace;
}

export type Toast = (message: string, error?: boolean) => void;
export type GetJSON = <T>(url: string) => Promise<T>;
