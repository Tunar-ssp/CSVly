import { useState } from "react";
import { useTranslation } from "react-i18next";

export function CodeToggle({ code, output }: { code: string; output?: string | null }) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  const [copied, setCopied] = useState(false);

  const copy = () => {
    void navigator.clipboard.writeText(code).then(() => {
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    });
  };

  return (
    <div className="code-toggle">
      <button className="link-btn" onClick={() => setOpen((v) => !v)}>
        {"</>"} {open ? t("chat.hide_code") : t("chat.show_code")}
      </button>
      {open && (
        <div className="code-panel fade-in">
          <button className="code-panel__copy" onClick={copy}>
            {copied ? t("chat.copied") : t("chat.copy_code")}
          </button>
          <pre>
            <code>{code}</code>
          </pre>
          {output && (
            <>
              <div className="code-panel__output-label">{t("chat.code_output")}</div>
              <pre className="code-panel__output">
                <code>{output}</code>
              </pre>
            </>
          )}
        </div>
      )}
    </div>
  );
}
