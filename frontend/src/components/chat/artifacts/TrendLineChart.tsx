"use client";

import React, { useMemo } from "react";
import {
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import type { TrendData } from "./types";

const SERIES_COLOR: Record<string, string> = {
  primary: "#2383E2",
  benchmark: "#B7791F",
  secondary: "#787774",
};

type Row = Record<string, string | number>;

export default function TrendLineChart({ data }: { data: TrendData }) {
  const { rows, series, unit } = useMemo(() => {
    const order: string[] = [];
    const byX = new Map<string, Row>();
    for (const s of data.series) {
      for (const point of s.points) {
        if (!byX.has(point.x)) {
          byX.set(point.x, { x: point.x });
          order.push(point.x);
        }
        byX.get(point.x)![s.key] = point.y;
      }
    }
    return { rows: order.map((x) => byX.get(x)!), series: data.series, unit: data.y_unit || "%" };
  }, [data]);

  return (
    <div>
      <div className="mb-1.5 flex flex-wrap items-center gap-3">
        {series.map((s) => (
          <span
            key={s.key}
            className="inline-flex items-center gap-1.5 text-[10px] text-[#787774] dark:text-[#9B9A97]"
          >
            <span
              aria-hidden="true"
              className="inline-block h-[2px] w-3.5"
              style={{
                backgroundColor: SERIES_COLOR[s.variant] ?? SERIES_COLOR.secondary,
                opacity: s.variant === "benchmark" ? 0.9 : 1,
              }}
            />
            {s.label}
          </span>
        ))}
      </div>
      <div className="h-[148px] w-full">
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={rows} margin={{ top: 6, right: 8, bottom: 0, left: -18 }}>
            <CartesianGrid strokeDasharray="2 4" stroke="rgba(120,119,116,0.18)" vertical={false} />
            <XAxis
              dataKey="x"
              tick={{ fontSize: 9, fill: "#9B9A97" }}
              tickLine={false}
              axisLine={{ stroke: "rgba(120,119,116,0.25)" }}
              interval="preserveStartEnd"
            />
            <YAxis
              tick={{ fontSize: 9, fill: "#9B9A97" }}
              tickLine={false}
              axisLine={false}
              width={34}
              domain={[0, 100]}
              tickFormatter={(v: number) => `${v}`}
            />
            <Tooltip
              cursor={{ stroke: "rgba(120,119,116,0.35)", strokeDasharray: "2 3" }}
              contentStyle={{
                borderRadius: 6,
                border: "1px solid rgba(120,119,116,0.25)",
                background: "var(--surface-hex, #fff)",
                color: "#191919",
                fontSize: 11,
                boxShadow: "none",
              }}
              formatter={(value: any, name: any) => [`${value}${unit}`, name]}
            />
            {series.map((s) => (
              <Line
                key={s.key}
                type="monotone"
                dataKey={s.key}
                name={s.label}
                stroke={SERIES_COLOR[s.variant] ?? SERIES_COLOR.secondary}
                strokeWidth={2}
                strokeDasharray={s.variant === "benchmark" ? "4 3" : undefined}
                dot={{ r: 2.5, strokeWidth: 0, fill: SERIES_COLOR[s.variant] ?? SERIES_COLOR.secondary }}
                activeDot={{ r: 3.5, strokeWidth: 0 }}
                connectNulls
                isAnimationActive={false}
              />
            ))}
          </LineChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
}
