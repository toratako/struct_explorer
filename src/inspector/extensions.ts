import type { Field, TypeRecord } from "../types.ts";

// Built-in extensions supply content; the inspector owns tab navigation and state.
export interface InspectorTab {
  id: string;
  label: string;
  title?: string;
  fieldOnly?: boolean;
  render(
    record: TypeRecord,
    field: Field | undefined,
  ): {
    // The inspector reads html only when this tab is visible.
    readonly html: string;
    count?: number;
  };
}
