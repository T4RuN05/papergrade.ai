/** Strict TypeScript mirror of backend/app/chat/artifacts.py schemas. */

export type ArtifactType =
  | "trend_line_chart"
  | "comparison_bar_chart"
  | "structured_data_table"
  | "kpi_summary_strip"
  | "printable_brief_card"
  | "action_link_card"
  | "textbook_figure_card";

export type ArtifactTone = "neutral" | "positive" | "warning" | "alert";

export interface ArtifactMeta {
  source: "sql" | "snapshot";
  sample_n?: number | null;
  caveat?: string | null;
}

export interface TrendPoint {
  x: string;
  y: number;
  meta?: Record<string, unknown> | null;
}

export interface TrendSeries {
  key: string;
  label: string;
  variant: "primary" | "benchmark" | "secondary";
  points: TrendPoint[];
}

export interface TrendData {
  x_label: string;
  y_unit: string;
  series: TrendSeries[];
}

export interface BarItem {
  label: string;
  value: number;
  max_value?: number | null;
  tone?: ArtifactTone;
  note?: string | null;
}

export interface BarData {
  orientation: "horizontal" | "vertical";
  unit: "marks" | "%" | "count";
  bars: BarItem[];
}

export interface TableColumn {
  key: string;
  label: string;
  align?: "left" | "right";
  sortable?: boolean;
}

export type TableCell = string | number | null;

export interface TableData {
  columns: TableColumn[];
  rows: Record<string, TableCell>[];
  export_filename?: string | null;
}

export interface KpiItem {
  label: string;
  value: string | number;
  delta?: string | null;
  tone?: ArtifactTone;
  subtext?: string | null;
}

export interface KpiData {
  items: KpiItem[];
}

export interface BriefSection {
  heading: string;
  bullets: string[];
}

export interface BriefData {
  badge: string;
  header_title: string;
  header_meta: string[];
  sections: BriefSection[];
  footer_note?: string | null;
}

export interface ActionItem {
  label: string;
  description?: string | null;
  href: string;
  tone?: "default" | "warning";
  disabled_reason?: string | null;
}

export interface ActionData {
  actions: ActionItem[];
}

export interface TextbookFigureData {
  figure_id: string;
  fig_label: string;
  caption: string;
  book_title: string;
  subject: string;
  printed_page?: number | null;
  pdf_page?: number | null;
  chapter_title?: string | null;
  image_url: string;
  width?: number | null;
  height?: number | null;
}

export interface ArtifactBase {
  id: string;
  title: string;
  subtitle?: string | null;
  meta: ArtifactMeta;
}

export type Artifact =
  | (ArtifactBase & { type: "trend_line_chart"; data: TrendData })
  | (ArtifactBase & { type: "comparison_bar_chart"; data: BarData })
  | (ArtifactBase & { type: "structured_data_table"; data: TableData })
  | (ArtifactBase & { type: "kpi_summary_strip"; data: KpiData })
  | (ArtifactBase & { type: "printable_brief_card"; data: BriefData })
  | (ArtifactBase & { type: "action_link_card"; data: ActionData })
  | (ArtifactBase & { type: "textbook_figure_card"; data: TextbookFigureData });

export const ARTIFACT_TYPES: ArtifactType[] = [
  "trend_line_chart",
  "comparison_bar_chart",
  "structured_data_table",
  "kpi_summary_strip",
  "printable_brief_card",
  "action_link_card",
  "textbook_figure_card",
];

/** Mirrors the backend allow-list. Never render an href that fails this. */
export const ALLOWED_ROUTE_PREFIXES = [
  "/student/",
  "/parent/",
  "/exams/",
  "/batches/",
  "/revaluations/",
  "/analytics/",
  "/submissions/",
] as const;

export function isAllowedRoute(href: unknown): href is string {
  if (typeof href !== "string") return false;
  const h = href.trim();
  if (!h.startsWith("/") || h.startsWith("//")) return false;
  if (/[\\:\s]/.test(h)) return false;
  const path = h.split("?")[0].split("#")[0];
  return ALLOWED_ROUTE_PREFIXES.some((p) => path === p.slice(0, -1) || path.startsWith(p));
}

export function isArtifact(value: unknown): value is Artifact {
  if (!value || typeof value !== "object") return false;
  const a = value as { type?: unknown; id?: unknown; data?: unknown; title?: unknown };
  return (
    typeof a.id === "string" &&
    typeof a.title === "string" &&
    typeof a.data === "object" &&
    a.data !== null &&
    ARTIFACT_TYPES.includes(a.type as ArtifactType)
  );
}
