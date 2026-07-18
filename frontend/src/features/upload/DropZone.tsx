import { useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import { useSessionStore } from "../../state/sessionStore";

const MAX_MB = 200;
const ACCEPT = ".csv,.tsv,.txt,.xlsx,.xls,.xlsm,.parquet";

export function DropZone() {
  const { t } = useTranslation();
  const input = useRef<HTMLInputElement>(null);
  const [dragOver, setDragOver] = useState(false);
  const uploadFile = useSessionStore((s) => s.uploadFile);
  const uploading = useSessionStore((s) => s.uploading);

  const handle = (file: File | undefined) => {
    if (file) void uploadFile(file);
  };

  return (
    <div
      className={`dropzone ${dragOver ? "dropzone--over" : ""}`}
      role="button"
      tabIndex={0}
      onClick={() => input.current?.click()}
      onKeyDown={(e) => e.key === "Enter" && input.current?.click()}
      onDragOver={(e) => {
        e.preventDefault();
        setDragOver(true);
      }}
      onDragLeave={() => setDragOver(false)}
      onDrop={(e) => {
        e.preventDefault();
        setDragOver(false);
        handle(e.dataTransfer.files[0]);
      }}
    >
      <input
        ref={input}
        type="file"
        accept={ACCEPT}
        hidden
        onChange={(e) => {
          handle(e.target.files?.[0]);
          e.target.value = "";
        }}
      />
      {uploading ? (
        <p className="dropzone__title">{t("upload.profiling")}</p>
      ) : (
        <>
          <p className="dropzone__title">{t("upload.drop_title")}</p>
          <p className="dropzone__hint">{t("upload.drop_hint", { maxMb: MAX_MB })}</p>
        </>
      )}
    </div>
  );
}
