/** Vertical version list; click an older version to restore it. */

import { Undo2 } from "lucide-react";
import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import { api } from "../../api/client";
import type { VersionInfo } from "../../api/types";
import { formatNumber, paramsToStrings } from "../../lib/format";
import { useSessionStore } from "../../state/sessionStore";
import { useUiStore } from "../../state/uiStore";

export function VersionTimeline() {
  const { t } = useTranslation();
  const lang = useUiStore((s) => s.language);
  const session = useSessionStore((s) => s.session);
  const revertTo = useSessionStore((s) => s.revertTo);
  const [versions, setVersions] = useState<VersionInfo[]>([]);

  const sessionId = session?.id;
  const current = session?.current_version;

  useEffect(() => {
    if (!sessionId || current == null) return;
    let cancelled = false;
    api
      .versions(sessionId)
      .then((v) => {
        if (!cancelled) setVersions(v);
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [sessionId, current]);

  if (!session?.has_data || versions.length === 0) return null;

  return (
    <div className="timeline">
        {[...versions].reverse().map((v) => {
          const isCurrent = v.version === current;
          const isRevert = v.kind === "revert";
          const summary = t(`events.${v.summary_key}`, paramsToStrings(v.summary_params));
          return (
            <div
              key={v.version}
              className={`timeline__item${isCurrent ? " is-current" : ""}${isRevert ? " timeline__item--revert" : ""}`}
            >
              <span className="timeline__dot" />
              <div className="timeline__body">
                <span className="timeline__head">
                  v{v.version}
                  <span className="timeline__rows">
                    {formatNumber(v.row_count, lang)}×{v.col_count}
                  </span>
                  {isCurrent && (
                    <span className="timeline__current-badge">{t("sidebar.current")}</span>
                  )}
                </span>
                <span className="timeline__summary" title={summary}>
                  {isRevert && <Undo2 size={10} className="timeline__revert-icon" />}
                  {summary}
                </span>
              </div>
              {!isCurrent && (
                <button
                  className="timeline__restore"
                  title={t("sidebar.restore_hint", { target: v.version })}
                  onClick={() => void revertTo(v.version)}
                >
                  {t("sidebar.restore")}
                </button>
              )}
            </div>
          );
        })}
    </div>
  );
}
