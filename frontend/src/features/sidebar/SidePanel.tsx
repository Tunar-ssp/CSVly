/** Right data panel: dataset summary + tabbed Preview / Columns / Versions + export bar. */

import { Download, History, Table2, TriangleAlert, Undo2 } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { api } from "../../api/client";
import { formatNumber, paramsToStrings } from "../../lib/format";
import { useSessionStore } from "../../state/sessionStore";
import { useUiStore } from "../../state/uiStore";
import { ColumnList } from "./ColumnList";
import { DataPreview } from "./DataPreview";
import { VersionTimeline } from "./VersionTimeline";

type Tab = "preview" | "columns" | "versions";

export function SidePanel() {
  const { t } = useTranslation();
  const lang = useUiStore((s) => s.language);
  const session = useSessionStore((s) => s.session);
  const profile = useSessionStore((s) => s.profile);
  const versions = useSessionStore((s) => s.versions);
  const undo = useSessionStore((s) => s.undo);
  const [tab, setTab] = useState<Tab>("preview");

  if (!session || !profile) return null;

  const warnings = profile.warnings.filter((w) => w.severity !== "info");

  const tabs: { id: Tab; icon: JSX.Element; label: string; badge?: number }[] = [
    { id: "preview", icon: <Table2 size={13} />, label: t("sidebar.preview") },
    { id: "columns", icon: <Table2 size={13} className="rotate-90" />, label: t("profile.columns_title"), badge: profile.column_count },
    { id: "versions", icon: <History size={13} />, label: t("sidebar.versions"), badge: versions.length },
  ];

  return (
    <aside className="side-panel">
      <div className="panel-summary">
        <p className="side-file" title={session.filename ?? ""}>
          {session.filename}
        </p>
        <p className="side-file__meta">
          <span className="version-badge">v{session.current_version}</span>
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
      </div>

      <div className="panel-tabs" role="tablist">
        {tabs.map((item) => (
          <button
            key={item.id}
            role="tab"
            aria-selected={tab === item.id}
            className={`panel-tab${tab === item.id ? " is-active" : ""}`}
            onClick={() => setTab(item.id)}
          >
            {item.icon}
            {item.label}
            {item.badge != null && <span className="panel-tab__badge">{item.badge}</span>}
          </button>
        ))}
      </div>

      <div className="panel-body">
        {tab === "preview" && <DataPreview />}
        {tab === "columns" && <ColumnList />}
        {tab === "versions" && <VersionTimeline />}
      </div>

      <div className="panel-actions">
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
      </div>
    </aside>
  );
}
