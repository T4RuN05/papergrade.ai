"use client";

import React from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

export function TrajectoryLineChart({
  data,
  showBatchAverage = false,
}: {
  data: Array<{
    exam_title: string;
    percentage: number;
    batch_average_pct?: number | null;
  }>;
  showBatchAverage?: boolean;
}) {
  if (!data || data.length === 0) {
    return (
      <div className="h-56 flex items-center justify-center text-xs text-ink-muted">
        No published exam trajectory yet.
      </div>
    );
  }

  return (
    <div className="h-60 w-full min-h-[220px]">
      <ResponsiveContainer width="100%" height={224} minHeight={220}>
        <LineChart data={data} margin={{ top: 8, right: 16, left: -12, bottom: 4 }}>
          <CartesianGrid strokeDasharray="3 3" stroke="var(--hairline, #e6e6e6)" />
          <XAxis
            dataKey="exam_title"
            tick={{ fontSize: 11, fill: "var(--ink-muted, #615d59)" }}
            tickLine={false}
          />
          <YAxis
            domain={[0, 100]}
            tick={{ fontSize: 11, fill: "var(--ink-muted, #615d59)" }}
            tickLine={false}
          />
          <Tooltip
            contentStyle={{
              backgroundColor: "var(--surface, #ffffff)",
              borderColor: "var(--hairline, #e6e6e6)",
              borderRadius: 8,
              fontSize: 12,
            }}
          />
          {showBatchAverage && <Legend wrapperStyle={{ fontSize: 12 }} />}
          <Line
            type="monotone"
            dataKey="percentage"
            name="Score %"
            stroke="#0075de"
            strokeWidth={2.2}
            dot={{ r: 3.5 }}
            activeDot={{ r: 5 }}
          />
          {showBatchAverage && (
            <Line
              type="monotone"
              dataKey="batch_average_pct"
              name="Batch Avg %"
              stroke="#a39e98"
              strokeWidth={1.8}
              strokeDasharray="4 4"
              dot={{ r: 3 }}
              connectNulls={false}
            />
          )}
        </LineChart>
      </ResponsiveContainer>
    </div>
  );
}

export function ScoreBandsBarChart({
  data,
}: {
  data: Array<{ band: string; count: number }>;
}) {
  return (
    <div className="h-56 w-full min-h-[210px]">
      <ResponsiveContainer width="100%" height={216} minHeight={210}>
        <BarChart data={data} margin={{ top: 8, right: 12, left: -16, bottom: 4 }}>
          <CartesianGrid strokeDasharray="3 3" stroke="var(--hairline, #e6e6e6)" />
          <XAxis
            dataKey="band"
            tick={{ fontSize: 11, fill: "var(--ink-muted, #615d59)" }}
            tickLine={false}
          />
          <YAxis
            allowDecimals={false}
            tick={{ fontSize: 11, fill: "var(--ink-muted, #615d59)" }}
            tickLine={false}
          />
          <Tooltip
            contentStyle={{
              backgroundColor: "var(--surface, #ffffff)",
              borderColor: "var(--hairline, #e6e6e6)",
              borderRadius: 8,
              fontSize: 12,
            }}
          />
          <Bar dataKey="count" name="Students" fill="#0075de" radius={[4, 4, 0, 0]} />
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}

export function LostMarksBarChart({
  data,
}: {
  data: Array<{ bucket: string; marks: number }>;
}) {
  if (!data || data.length === 0 || data.every((d) => !d.marks)) {
    return (
      <div className="h-56 flex items-center justify-center text-xs text-ink-muted">
        No lost-marks breakdown yet.
      </div>
    );
  }
  return (
    <div className="h-56 w-full min-h-[210px]">
      <ResponsiveContainer width="100%" height={216} minHeight={210}>
        <BarChart data={data} margin={{ top: 8, right: 12, left: -16, bottom: 4 }}>
          <CartesianGrid strokeDasharray="3 3" stroke="var(--hairline, #e6e6e6)" />
          <XAxis
            dataKey="bucket"
            tick={{ fontSize: 11, fill: "var(--ink-muted, #615d59)" }}
            tickLine={false}
          />
          <YAxis
            tick={{ fontSize: 11, fill: "var(--ink-muted, #615d59)" }}
            tickLine={false}
          />
          <Tooltip
            contentStyle={{
              backgroundColor: "var(--surface, #ffffff)",
              borderColor: "var(--hairline, #e6e6e6)",
              borderRadius: 8,
              fontSize: 12,
            }}
          />
          <Bar dataKey="marks" name="Lost Marks" fill="#dd5b00" radius={[4, 4, 0, 0]} />
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}
