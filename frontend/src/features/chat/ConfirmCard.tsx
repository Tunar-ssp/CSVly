import { TriangleAlert } from "lucide-react";
import { useTranslation } from "react-i18next";

import type { ConfirmationPayload } from "../../api/types";
import { paramsToStrings } from "../../lib/format";
import { useSessionStore } from "../../state/sessionStore";

interface Props {
  payload: ConfirmationPayload;
  state: "pending" | "applying" | "resolved";
}

export function ConfirmCard({ payload, state }: Props) {
  const { t } = useTranslation();
  const confirm = useSessionStore((s) => s.confirm);
  const cancel = useSessionStore((s) => s.cancel);

  const params = {
    ...paramsToStrings(payload.summary_params),
    rows_removed: String(payload.rows_before - payload.rows_after),
    pct: String(payload.summary_params?.pct ?? ""),
    // history rows saved before new_version existed would otherwise show "vundefined"
    new_version: payload.new_version != null ? String(payload.new_version) : "?",
    n: String(payload.summary_params?.count ?? payload.cols_before - payload.cols_after),
  };

  const titleKey =
    payload.tool === "drop_columns"
      ? "confirm.title_cols"
      : payload.rows_before !== payload.rows_after
        ? "confirm.title_rows"
        : "confirm.title_generic";

  return (
    <div className="confirm-card fade-in">
      <p className="confirm-card__text">
        <TriangleAlert size={15} /> {t(titleKey, params)}
      </p>
      {state === "pending" && (
        <div className="confirm-card__buttons">
          <button className="btn btn--primary" onClick={() => void confirm(payload.action_id)}>
            {t("confirm.yes")}
          </button>
          <button className="btn" onClick={() => void cancel(payload.action_id)}>
            {t("confirm.no")}
          </button>
        </div>
      )}
      {state === "applying" && <p className="confirm-card__status">{t("confirm.applying")}</p>}
    </div>
  );
}
