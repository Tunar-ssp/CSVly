import * as echarts from "echarts";
import { Download } from "lucide-react";
import { useEffect, useRef } from "react";
import { useTranslation } from "react-i18next";

import type { ChartSpec } from "../../api/types";
import { useUiStore } from "../../state/uiStore";
import { buildOption } from "./chartTheme";

export function ChartRenderer({ spec }: { spec: ChartSpec }) {
  const container = useRef<HTMLDivElement>(null);
  const chart = useRef<echarts.ECharts | null>(null);
  const theme = useUiStore((s) => s.theme);
  const { t } = useTranslation();

  useEffect(() => {
    if (!container.current) return;
    chart.current = echarts.init(container.current);
    const observer = new ResizeObserver(() => chart.current?.resize());
    observer.observe(container.current);
    return () => {
      observer.disconnect();
      chart.current?.dispose();
      chart.current = null;
    };
  }, []);

  useEffect(() => {
    // re-read CSS variables on theme change
    chart.current?.setOption(buildOption(spec), { notMerge: true });
  }, [spec, theme]);

  const download = () => {
    if (!chart.current) return;
    const url = chart.current.getDataURL({
      pixelRatio: 2,
      backgroundColor: getComputedStyle(document.documentElement)
        .getPropertyValue("--surface-2")
        .trim(),
    });
    const a = document.createElement("a");
    a.href = url;
    a.download = `${spec.title || "chart"}.png`;
    a.click();
  };

  return (
    <div className="chart-block">
      <div ref={container} className="chart-canvas" />
      <button className="link-btn" onClick={download}>
        <Download size={13} /> {t("chat.download_chart")}
      </button>
    </div>
  );
}
