/** Minimal highlight.js build: python only (all agent code is python). */

import hljs from "highlight.js/lib/core";
import python from "highlight.js/lib/languages/python";

hljs.registerLanguage("python", python);

export function highlightPython(code: string): string {
  try {
    return hljs.highlight(code, { language: "python" }).value;
  } catch {
    return code;
  }
}
