/** Columns tab: per-column type icon, null-% bar, distinct count. */

import { Calendar, Hash, ToggleLeft, Type } from "lucide-react";
import { useTranslation } from "react-i18next";

import { formatNumber } from "../../lib/format";
import { useSessionStore } from "../../state/sessionStore";
import { useUiStore } from "../../state/uiStore";

function TypeIcon({ semantic }: { semantic: string }) {
  const size = 12;
  if (semantic.includes("date") || semantic.includes("time")) return <Calendar size={size} />;
  if (semantic.includes("bool")) return <ToggleLeft size={size} />;
  if (semantic.includes("numeric") || semantic.includes("int") || semantic.includes("float"))
    return <Hash size={size} />;
  return <Type size={size} />;
}

export function ColumnList() {
  const { t } = useTranslation();
  const lang = useUiStore((s) => s.language);
  const profile = useSessionStore((s) => s.profile);
  if (!profile) return null;

  return (
    <div className="col-list">
      {profile.columns.map((c) => (
        <div key={c.name} className="col-item" title={`${c.name} · ${c.dtype}`}>
          <span className="col-item__icon">
            <TypeIcon semantic={c.semantic_type} />
          </span>
          <div className="col-item__body">
            <div className="col-item__row">
              <span className="col-item__name">{c.name}</span>
              <span className="col-item__type">{c.semantic_type}</span>
            </div>
            <div className="col-item__row col-item__row--meta">
              <span className="col-item__meta">
                {c.unique_count != null &&
                  t("sidebar.distinct", { n: formatNumber(c.unique_count, lang) })}
              </span>
              {c.null_pct > 0 && (
                <span className="col-item__nulls" title={`${c.null_count} ∅`}>
                  <span className="null-bar">
                    <span
                      className="null-bar__fill"
                      style={{ width: `${Math.min(100, Math.max(2, c.null_pct))}%` }}
                    />
                  </span>
                  {c.null_pct}%∅
                </span>
              )}
            </div>
          </div>
        </div>
      ))}
    </div>
  );
}
