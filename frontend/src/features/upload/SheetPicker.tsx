import { useTranslation } from "react-i18next";

import { useSessionStore } from "../../state/sessionStore";

export function SheetPicker() {
  const { t } = useTranslation();
  const sheets = useSessionStore((s) => s.sheets);
  const chooseSheet = useSessionStore((s) => s.chooseSheet);
  const uploading = useSessionStore((s) => s.uploading);

  if (!sheets) return null;
  return (
    <div className="sheet-picker fade-in">
      <p className="sheet-picker__hint">{t("upload.sheet_hint")}</p>
      <div className="chip-row">
        {sheets.map((name) => (
          <button
            key={name}
            className="chip"
            disabled={uploading}
            onClick={() => void chooseSheet(name)}
          >
            {name}
          </button>
        ))}
      </div>
    </div>
  );
}
