import type { GetJSON } from "../../src/types.ts";
import { createAbiTab } from "./abi.ts";
import "./abi.css";

export async function loadAbiTab(url: URL, getJSON: GetJSON) {
  return createAbiTab(await getJSON<unknown>(url.href));
}
