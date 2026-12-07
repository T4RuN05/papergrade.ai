"use client";

import React, { useMemo, useState } from "react";
import { ArrowDownUp, Download } from "lucide-react";
import type { TableCell, TableData } from "./types";

function sanitizeCsvCell(value: TableCell): string {
  const raw = value == null ? "" : String(value);
  // Formula-injection guard: prefix dangerous leading characters.
  const guarded = /^[=+\-@]/.test(raw) ? `'${raw}` : raw;
  return /[",\n\r]/.test(guarded) ? `"${guarded.replace(/"/g, '""')}"` : guarded;
}

function buildCsv(data: TableData): string {
  const header = data.columns.map((c) => sanitizeCsvCell(c.label)).join(",");
  const lines = data.rows.map((row) =>
    data.columns.map((col) => sanitizeCsvCell((row[col.key] ?? null) as TableCell)).join(",")
  );
  return [header, ...lines].join("\r\n");
}

export default function StructuredDataTable({ data }: { data: TableData }) {
  const [sort, setSort] = useState<{ key: string; dir: "asc" | "desc" } | null>(null);

  const rows = useMemo(() => {
    if (!sort) return data.rows;
    const copy = [...data.rows];
    copy.sort((a, b) => {
      const av = a[sort.key];
      const bv = b[sort.key];
      const aNum = typeof av === "number" ? av : Number(av);
      const bNum = typeof bv === "number" ? bv : Number(bv);
      const bothNumeric = Number.isFinite(aNum) && Number.isFinite(bNum) && av !== null && bv !== null;
      if (bothNumeric) return sort.dir === "asc" ? aNum - bNum : bNum - aNum;
      const as = String(av ?? "");
      const bs = String(bv ?? "");
      return sort.dir === "asc" ? as.localeCompare(bs) : bs.localeCompare(as);
    });
    return copy;
  }, [data.rows, sort]);

  const toggleSort = (key: string) => {
    setSort((prev) =>
      prev && prev.key === key ? { key, dir: prev.dir === "asc" ? "desc" : "asc" } : { key, dir: "asc" }
    );
  };

  const exportCsv = () => {
    const csv = buildCsv(data);
    const blob = new Blob([csv], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = (data.export_filename || "mark-table.csv").replace(/[^a-zA-Z0-9._-]/g, "-");
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
    URL.revokeObjectURL(url);
  };

  return (
    <div>
      <div className="overflow-x-auto overscroll-x-contain">
        <table className="w-full min-w-[280px] border-collapse text-left text-[10.5px]">
          <thead>
            <tr className="border-b border-black/[0.08] dark:border-white/[0.09]">
              {data.columns.map((col) => (
                <th
                  key={col.key}
                  scope="col"
                  className={`whitespace-nowrap px-1.5 py-1 font-medium text-[#787774] dark:text-[#9B9A97] ${
                    col.align === "right" ? "text-right" : "text-left"
                  }`}
                >
                  {col.sortable === false ? (
                    col.label
                  ) : (
                    <button
                      type="button"
                      onClick={() => toggleSort(col.key)}
                      className="inline-flex items-center gap-0.5 hover:text-[#191919] dark:hover:text-[#F6F5F4]"
                      aria-label={`Sort by ${col.label}`}
                    >
                      {col.label}
                      <ArrowDownUp className={`h-2.5 w-2.5 ${sort?.key === col.key ? "opacity-100" : "opacity-40"}`} />
                    </button>
                  )}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {rows.map((row, index) => (
              <tr
                key={index}
                className="border-b border-black/[0.05] last:border-0 dark:border-white/[0.06]"
              >
                {data.columns.map((col) => (
                  <td
                    key={col.key}
                    className={`whitespace-nowrap px-1.5 py-1 tabular-nums ${
                      col.align === "right" ? "text-right" : "text-left"
                    }`}
                  >
                    {row[col.key] == null ? "—" : String(row[col.key])}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="mt-2 flex justify-end">
        <button
          type="button"
          onClick={exportCsv}
          className="inline-flex items-center gap-1 rounded-sm border border-black/[0.08] px-1.5 py-1 text-[10px] text-[#787774] hover:text-[#191919] dark:border-white/[0.09] dark:text-[#9B9A97] dark:hover:text-[#F6F5F4]"
        >
          <Download className="h-3 w-3" />
          Export CSV
        </button>
      </div>
    </div>
  );
}
