/** ECharts option factory derived from design tokens.
    Series colors follow the validated categorical order — never re-sorted. */

import type { EChartsOption, SeriesOption } from "echarts";

import type { ChartSpec } from "../../api/types";

function cssVar(name: string): string {
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim();
}

export function seriesPalette(): string[] {
  return [1, 2, 3, 4, 5, 6].map((i) => cssVar(`--series-${i}`));
}

export function buildOption(spec: ChartSpec): EChartsOption {
  const textSecondary = cssVar("--text-secondary");
  const textMuted = cssVar("--text-muted");
  const border = cssVar("--border");
  const surface = cssVar("--surface-2");
  const palette = seriesPalette();

  const base: EChartsOption = {
    color: palette,
    animationDuration: 300,
    grid: { left: 8, right: 16, top: spec.title ? 40 : 16, bottom: 8, containLabel: true },
    title: spec.title
      ? {
          text: spec.title,
          textStyle: { fontSize: 13, fontWeight: 500, color: cssVar("--text-primary") },
          left: 0,
        }
      : undefined,
    tooltip: {
      confine: true,
      trigger: spec.type === "scatter" || spec.type === "pie" ? "item" : "axis",
      backgroundColor: surface,
      borderColor: border,
      borderWidth: 1,
      textStyle: { color: cssVar("--text-primary"), fontSize: 12 },
      axisPointer: { type: "line", lineStyle: { color: border } },
    },
    legend:
      spec.series.length > 1
        ? {
            bottom: 0,
            icon: "circle",
            itemWidth: 8,
            itemHeight: 8,
            textStyle: { color: textSecondary, fontSize: 11 },
          }
        : undefined,
  };

  if (spec.type === "pie") {
    return {
      ...base,
      series: [
        {
          type: "pie",
          radius: ["45%", "72%"],
          itemStyle: { borderColor: surface, borderWidth: 2, borderRadius: 3 },
          label: { color: textSecondary, fontSize: 11 },
          data: spec.x.map((label, i) => ({
            name: String(label ?? ""),
            value: spec.series[0]?.data[i] ?? 0,
          })),
        },
      ],
    };
  }

  const categoryAxis = {
    type: "category" as const,
    data: spec.x.map((v) => (v == null ? "" : String(v))),
    axisLine: { lineStyle: { color: border } },
    axisTick: { show: false },
    axisLabel: {
      color: textMuted,
      fontSize: 11,
      hideOverlap: true,
      ...(spec.x.length > 12 ? { rotate: 35 } : {}),
    },
    name: spec.x_label || undefined,
    nameTextStyle: { color: textMuted, fontSize: 11 },
  };
  const valueAxis = {
    type: "value" as const,
    splitLine: { lineStyle: { color: border, width: 0.5 } },
    axisLabel: { color: textMuted, fontSize: 11 },
    name: spec.y_label || undefined,
    nameTextStyle: { color: textMuted, fontSize: 11 },
  };

  const series: SeriesOption[] = spec.series.map((s) => {
    switch (spec.type) {
      case "line":
      case "area":
        return {
          type: "line",
          name: s.name,
          data: s.data,
          smooth: false,
          symbol: spec.x.length <= 40 ? "circle" : "none",
          symbolSize: 6,
          lineStyle: { width: 2 },
          areaStyle: spec.type === "area" ? { opacity: 0.14 } : undefined,
        };
      case "scatter":
        return { type: "scatter", name: s.name, data: s.data, symbolSize: 9 };
      default: // bar / histogram
        return {
          type: "bar",
          name: s.name,
          data: s.data,
          barMaxWidth: 36,
          barGap: "12%",
          itemStyle: { borderRadius: [4, 4, 0, 0] },
        };
    }
  });

  return { ...base, xAxis: categoryAxis, yAxis: valueAxis, series };
}
