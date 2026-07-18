/** The band under the header: filename · vN · shape, stat cards, warnings, undo. */

import { useState } from "react";
import { useTranslation } from "react-i18next";

import { api } from "../../api/client";
import { formatDateShort, formatNumber, paramsToStrings } from "../../lib/format";
import { useSessionStore } from "../../state/sessionStore";
import { useUiStore } from "../../state/uiStore";

export function ProfileBand() {
  const { t } = useTranslation();
  const lang = useUiStore((s) => s.language);
  const session = useSessionStore((s) => s.session);
  const profile = useSessionStore((s) => s.profile);
  const undo = useSessionStore((s) => s.undo);
  const [showColumns, setShowColumns] = useState(false);

  if (!session || !profile) return null;

  const nullTotal = profile.columns.reduce((acc, c) => acc + c.null_count, 0);
  const worstNullColumn = [...profile.columns].sort((a, b) => b.null_count - a.null_count)[0];
  const warnings = profile.warnings.filter((w) => w.severity !== "info");

  return (
    <section className="profile-band fade-in">
      <div className="profile-band__head">
        <span className="profile-band__file">
          {session.filename}
          <span className="profile-band__meta">
            {" · "}
            {t("profile.version", { version: session.current_version })}
            {" · "}
            {formatNumber(profile.row_count, lang)} {t("profile.rows")}
            {" · "}
            {profile.column_count} {t("profile.cols")}
          </span>
        </span>
        <span className="profile-band__actions">
          <a className="link-btn" href={api.exportCsvUrl(session.id)} download>
            ↓ CSV
          </a>
          <a className="link-btn" href={api.exportScriptUrl(session.id)} download>
            ↓ .py
          </a>
          {session.current_version > 0 && (
            <button className="link-btn link-btn--accent" onClick={() => void undo()}>
              ⟲ {t("profile.revert")}
            </button>
          )}
        </span>
      </div>

      <div className="stat-grid">
        <div className="stat-card">
          <p className="stat-card__label">{t("profile.nulls_stat")}</p>
          <p className="stat-card__value">
            {t("profile.nulls_value", { n: formatNumber(nullTotal, lang) })}
            {worstNullColumn && worstNullColumn.null_count > 0 && (
              <span className="stat-card__note">
                {" "}
                {t("profile.in_column", { column: worstNullColumn.name })}
              </span>
            )}
          </p>
        </div>
        <div className="stat-card">
          <p className="stat-card__label">
            {profile.date_range ? t("profile.period") : t("profile.duplicates")}
          </p>
          <p className="stat-card__value">
            {profile.date_range
              ? `${formatDateShort(profile.date_range.min, lang)} — ${formatDateShort(profile.date_range.max, lang)}`
              : formatNumber(profile.duplicate_row_count, lang)}
          </p>
        </div>
      </div>

      {warnings.length > 0 && (
        <div className="warning-list">
          {warnings.slice(0, 4).map((w, i) => (
            <span key={i} className="warning-badge" title={w.key}>
              ⚠ {t(`warnings.${w.key}`, { ...paramsToStrings(w.params), column: w.column ?? "" })}
            </span>
          ))}
        </div>
      )}

      <button className="link-btn profile-band__toggle" onClick={() => setShowColumns((v) => !v)}>
        {showColumns ? "−" : "+"} {t("profile.columns_title")}
      </button>
      {showColumns && (
        <div className="column-list fade-in">
          {profile.columns.map((c) => (
            <div key={c.name} className="column-row">
              <span className="column-row__name">{c.name}</span>
              <span className="column-row__type">{c.semantic_type}</span>
              <span className="column-row__nulls">
                {c.null_count > 0 ? `${c.null_pct}%∅` : ""}
              </span>
            </div>
          ))}
        </div>
      )}
    </section>
  );
}
