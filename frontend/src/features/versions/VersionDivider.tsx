import { Download, Undo2 } from "lucide-react";
import { useTranslation } from "react-i18next";

import { api } from "../../api/client";
import type { VersionCreatedPayload } from "../../api/types";
import { formatNumber, paramsToStrings } from "../../lib/format";
import { useSessionStore } from "../../state/sessionStore";
import { useUiStore } from "../../state/uiStore";

export function VersionDivider({ payload }: { payload: VersionCreatedPayload }) {
  const { t } = useTranslation();
  const lang = useUiStore((s) => s.language);
  const session = useSessionStore((s) => s.session);
  const revertTo = useSessionStore((s) => s.revertTo);

  const summary = t(`events.${payload.summary_key}`, paramsToStrings(payload.summary_params));

  return (
    <div className="version-divider fade-in">
      <div className="version-divider__line" />
      <span className="version-divider__label" title={summary}>
        {t("events.version_created", {
          version: payload.version,
          rows: formatNumber(payload.row_count, lang),
        })}
      </span>
      {session && (
        <a
          className="link-btn link-btn--accent"
          href={api.exportCsvUrl(session.id, payload.version)}
          download
        >
          <Download size={13} /> {t("events.download_clean")}
        </a>
      )}
      {session && payload.kind !== "revert" && session.current_version !== payload.parent_version && (
        <button
          className="link-btn"
          onClick={() => void revertTo(payload.parent_version)}
          title={t("events.revert_hint", { target: payload.parent_version })}
        >
          <Undo2 size={13} /> {t("profile.revert")}
        </button>
      )}
      <div className="version-divider__line" />
    </div>
  );
}
