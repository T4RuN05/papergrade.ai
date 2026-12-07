"use client";

import React, { useMemo } from "react";
import {
  Bar,
  BarChart,
  Cell,
  LabelList,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import type { BarData, ArtifactTone } from "./types";

const TONE_FILL: Record<ArtifactTone, string> = {
  neutral: "#8A8886",
  positive: "#3F9A47",
  warning: "#C08A22",
  alert: "#D64545",
};

const UNIT_SUFFIX: Record<BarData["unit"], string> = {
  marks: " marks",
  "%": "%",
  count: "",
};

export default function ComparisonBarChart({ data }: { data: BarData }) {
  const unit = UNIT_SUFFIX[data.unit] ?? "";
  const rows = useMemo(
    () =>
      data.bars.map((bar, index) => ({
        key: `${index}-${bar.label}`,
        label: bar.label,
        value: bar.value,
        tone: bar.tone ?? "neutral",
      })),
    [data]
  );

  const horizontal = data.orientation !== "vertical";
  const maxValue = useMemo(() => Math.max(...rows.map((r) => r.value), 1), [rows]);

  return (
    <div className="h-[150px] w-full">
      <ResponsiveContainer width="100%" height="100%">
        <BarChart
          data={rows}
          layout={horizontal ? "vertical" : "horizontal"}
          margin={horizontal ? { top: 2, right: 24, bottom: 2, left: 0 } : { top: 12, right: 4, bottom: 2, left: 4 }}
          barCategoryGap={horizontal ? "22%" : "26%"}
        >
          {horizontal ? (
            <>
              <XAxis type="number" hide domain={[0, maxValue * 1.15]} />
              <YAxis
                type="category"
                dataKey="label"
                width={104}
                tick={{ fontSize: 9.5, fill: "#787774" }}
                tickLine={false}
                axisLine={false}
                interval={0}
              />
            </>
          ) : (
            <>
              <XAxis
                dataKey="label"
                tick={{ fontSize: 9, fill: "#787774" }}
                tickLine={false}
                axisLine={{ stroke: "rgba(120,119,116,0.25)" }}
                interval={0}
              />
              <YAxis hide domain={[0, maxValue * 1.15]} />
            </>
          )}
          <Tooltip
            cursor={{ fill: "rgba(120,119,116,0.08)" }}
            contentStyle={{
              borderRadius: 6,
              border: "1px solid rgba(120,119,116,0.25)",
              background: "#FFFFFF",
              color: "#191919",
              fontSize: 11,
              boxShadow: "none",
            }}
            formatter={(value: any) => [`${value}${unit}`, ""]}
            labelFormatter={(label: any) => label}
          />
          <Bar dataKey="value" isAnimationActive={false} radius={0}>
            {rows.map((row) => (
              <Cell key={row.key} fill={TONE_FILL[row.tone as ArtifactTone]} />
            ))}
            <LabelList
              dataKey="value"
              position={horizontal ? "right" : "top"}
              formatter={(value: any) => `${value}${unit === "%" ? "%" : ""}`}
              style={{ fontSize: 9.5, fill: "#787774", fontVariantNumeric: "tabular-nums" }}
            />
          </Bar>
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}
