/** One-click multi-step workflow templates. Each sends a crafted prompt in
 * deep mode (they are complex by definition). */

import { LineChart, ShieldCheck, TrendingUp, Wand2 } from "lucide-react";
import { useTranslation } from "react-i18next";

import { useChatStore } from "../../state/chatStore";
import { useSessionStore } from "../../state/sessionStore";

const RECIPES = [
  { id: "prep_ml", icon: <Wand2 size={14} /> },
  { id: "regression", icon: <LineChart size={14} /> },
  { id: "forecast", icon: <TrendingUp size={14} /> },
  { id: "audit", icon: <ShieldCheck size={14} /> },
] as const;

export function Recipes({ compact = false }: { compact?: boolean }) {
  const { t } = useTranslation();
  const send = useSessionStore((s) => s.send);
  const busy = useChatStore((s) => s.busy);

  return (
    <div className={`recipes${compact ? " recipes--compact" : ""}`}>
      {!compact && <p className="recipes__title">{t("recipes.title")}</p>}
      <div className="recipes__row">
        {RECIPES.map((r) => (
          <button
            key={r.id}
            className="recipe-pill"
            disabled={busy}
            title={t(`recipes.${r.id}_hint`)}
            onClick={() => void send(t(`recipes.${r.id}_prompt`), "deep")}
          >
            {r.icon}
            {t(`recipes.${r.id}`)}
          </button>
        ))}
      </div>
    </div>
  );
}
