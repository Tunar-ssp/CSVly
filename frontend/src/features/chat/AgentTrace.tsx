/** Per-turn agent activity: which tools ran, in order, live. */

import { Check, ChevronDown, ChevronRight, Loader2 } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import type { TraceStep } from "../../state/chatStore";

export function AgentTrace({ trace, streaming }: { trace: TraceStep[]; streaming: boolean }) {
  const { t } = useTranslation();
  const [open, setOpen] = useState(false);
  if (trace.length === 0) return null;

  const running = trace.find((s) => s.status === "running");

  return (
    <div className="trace">
      <button className="trace__head" onClick={() => setOpen((v) => !v)}>
        {open ? <ChevronDown size={13} /> : <ChevronRight size={13} />}
        {streaming && running ? (
          <>
            <Loader2 size={12} className="spin" />
            {t(`tools.${running.tool}`, { defaultValue: running.tool })}
          </>
        ) : (
          t("chat.trace_summary", { count: trace.length })
        )}
      </button>
      {open && (
        <ol className="trace__list fade-in">
          {trace.map((step, i) => (
            <li key={i} className={`trace__step trace__step--${step.status}`}>
              {step.status === "running" ? (
                <Loader2 size={12} className="spin" />
              ) : (
                <Check size={12} />
              )}
              <span className="trace__tool">
                {t(`tools.${step.tool}`, { defaultValue: step.tool })}
              </span>
            </li>
          ))}
        </ol>
      )}
    </div>
  );
}
