/** Left sidebar: file card + data preview + version timeline + exports. */

import { Download, TriangleAlert, Undo2 } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { api } from "../../api/client";
import { formatNumber, paramsToStrings } from "../../lib/format";
import { useSessionStore } from "../../state/sessionStore";
import { useUiStore } from "../../state/uiStore";
import { DataPreview } from "./DataPreview";
import { VersionTimeline } from "./VersionTimeline";

export function SidePanel() {
  const { t } = useTranslation();
  const lang = useUiStore((s) => s.language);
  const session = useSessionStore((s) => s.session);
  const profile = useSessionStore((s) => s.profile);
  const undo = useSessionStore((s) => s.undo);
  const [showColumns, setShowColumns] = useState(false);

  if (!session || !profile) return null;

  const warnings = profile.warnings.filter((w) => w.severity !== "info");

  return (
    <aside className="side-panel">
      <section className="side-section">
        <p className="side-file" title={session.filename ?? ""}>
          {session.filename}
        </p>
        <p className="side-file__meta">
          {t("profile.version", { version: session.current_version })}
          {" · "}
          {formatNumber(profile.row_count, lang)} {t("profile.rows")}
          {" · "}
          {profile.column_count} {t("profile.cols")}
        </p>
        {warnings.length > 0 && (
          <div className="warning-list warning-list--side">
            {warnings.slice(0, 3).map((w, i) => (
              <span key={i} className="warning-badge" title={w.key}>
                <TriangleAlert size={12} />{" "}
                {t(`warnings.${w.key}`, { ...paramsToStrings(w.params), column: w.column ?? "" })}
              </span>
            ))}
          </div>
        )}
        <button className="link-btn side-section__toggle" onClick={() => setShowColumns((v) => !v)}>
          {showColumns ? "−" : "+"} {t("profile.columns_title")}
        </button>
        {showColumns && (
          <div className="column-list fade-in">
            {profile.columns.map((c) => (
              <div key={c.name} className="column-row">
                <span className="column-row__name">{c.name}</span>
                <span className="column-row__type">{c.semantic_type}</span>
                <span className="column-row__nulls">{c.null_count > 0 ? `${c.null_pct}%∅` : ""}</span>
              </div>
            ))}
          </div>
        )}
      </section>

      <DataPreview />
      <VersionTimeline />

      <section className="side-section side-section--actions">
        <a className="link-btn" href={api.exportCsvUrl(session.id)} download>
          <Download size={13} /> CSV
        </a>
        <a className="link-btn" href={api.exportScriptUrl(session.id)} download>
          <Download size={13} /> .py
        </a>
        {session.current_version > 0 && (
          <button className="link-btn link-btn--accent" onClick={() => void undo()}>
            <Undo2 size={13} /> {t("profile.revert")}
          </button>
        )}
      </section>
    </aside>
  );
}
