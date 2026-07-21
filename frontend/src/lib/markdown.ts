import DOMPurify from "dompurify";
import { marked } from "marked";

import { highlightPython } from "./highlight";

marked.setOptions({ gfm: true, breaks: true });
marked.use({
  renderer: {
    code({ text, lang }) {
      const language = (lang || "").toLowerCase();
      const body =
        language === "python" || language === "py"
          ? highlightPython(text)
          : text.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
      return `<pre><code class="hljs">${body}</code></pre>`;
    },
  },
});

// LLM output is untrusted — sanitize everything, keep only formatting tags.
// span/class are needed for highlight.js token markup (class values are inert).
const SANITIZE = {
  ALLOWED_TAGS: [
    "p", "br", "strong", "em", "del", "code", "pre", "blockquote",
    "ul", "ol", "li", "h1", "h2", "h3", "h4", "h5", "h6",
    "table", "thead", "tbody", "tr", "th", "td", "hr", "a", "span",
  ],
  ALLOWED_ATTR: ["href", "target", "rel", "class"],
};

DOMPurify.addHook("afterSanitizeAttributes", (node) => {
  if (node.tagName === "A") {
    node.setAttribute("target", "_blank");
    node.setAttribute("rel", "noopener noreferrer");
  }
});

export function renderMarkdown(text: string): string {
  const html = marked.parse(text, { async: false });
  return DOMPurify.sanitize(html, SANITIZE);
}
