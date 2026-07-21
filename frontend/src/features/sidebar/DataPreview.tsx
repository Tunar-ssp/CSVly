/** First-rows table of the current version; refetches when the version changes. */

import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import { api } from "../../api/client";
import type { RowsPreview } from "../../api/types";
import { useSessionStore } from "../../state/sessionStore";

const NUMERIC = new Set(["Int64", "Int32", "Float64", "Float32", "UInt64", "UInt32"]);

export function DataPreview() {
  const { t } = useTranslation();
  const session = useSessionStore((s) => s.session);
  const [data, setData] = useState<RowsPreview | null>(null);
  const [open, setOpen] = useState(true);

  const sessionId = session?.id;
  const version = session?.current_version;

  useEffect(() => {
    if (!sessionId || version == null) return;
    let cancelled = false;
    api
      .rows(sessionId)
      .then((r) => {
        if (!cancelled) setData(r);
      })
      .catch(() => {
        if (!cancelled) setData(null);
      });
    return () => {
      cancelled = true;
    };
  }, [sessionId, version]);

  if (!session?.has_data) return null;

  return (
    <section className="side-section">
      <button className="side-section__title" onClick={() => setOpen((v) => !v)}>
        {t("sidebar.preview")}
        <span className="side-section__chevron">{open ? "−" : "+"}</span>
      </button>
      {open && data && (
        <div className="preview-scroll fade-in">
          <table className="preview-table">
            <thead>
              <tr>
                {data.columns.map((c, i) => (
                  <th key={c} className={NUMERIC.has(data.dtypes[i]) ? "num" : undefined}>
                    {c}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {data.rows.map((row, ri) => (
                <tr key={ri}>
                  {row.map((v, ci) => (
                    <td key={ci} className={NUMERIC.has(data.dtypes[ci]) ? "num" : undefined}>
                      {v ?? <span className="null-cell">∅</span>}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
          <p className="preview-note">
            {t("sidebar.preview_note", { n: data.rows.length, total: data.total_rows })}
          </p>
        </div>
      )}
    </section>
  );
}
