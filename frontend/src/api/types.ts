/** Mirrors of the backend Pydantic schemas. */

export type Language = "az" | "en";

export interface IngestWarning {
  key: string;
  column: string | null;
  params: Record<string, unknown>;
  severity: "info" | "warning";
}

export interface ColumnProfile {
  name: string;
  dtype: string;
  semantic_type: string;
  null_count: number;
  null_pct: number;
  unique_count: number | null;
  min: unknown;
  max: unknown;
  mean: number | null;
  std: number | null;
  top_values: { value: unknown; count: number }[] | null;
  sample_values: string[] | null;
}

export interface DataProfile {
  file: {
    filename: string;
    size_bytes: number;
    format: string;
    encoding: string | null;
    separator: string | null;
    sheet_name: string | null;
  };
  row_count: number;
  column_count: number;
  duplicate_row_count: number;
  columns: ColumnProfile[];
  warnings: IngestWarning[];
  date_range: { column: string; min: string; max: string } | null;
}

export interface SessionInfo {
  id: string;
  language: Language;
  created_at: string;
  filename: string | null;
  current_version: number;
  has_data: boolean;
  title: string | null;
}

export interface VersionInfo {
  version: number;
  parent_version: number;
  kind: "upload" | "mutation" | "revert";
  summary_key: string;
  summary_params: Record<string, unknown>;
  row_count: number;
  col_count: number;
  created_at: string;
}

export interface ChartSeries {
  name: string;
  data: (number | null)[];
}

export interface ChartSpec {
  type: "bar" | "line" | "area" | "scatter" | "pie" | "histogram";
  title: string;
  x: (string | number | null)[];
  series: ChartSeries[];
  x_label: string;
  y_label: string;
  downsampled: boolean;
}

export interface ApiMessage {
  id: string;
  role: "user" | "assistant" | "system";
  content: string;
  created_at: string;
  code: string | null;
  chart: ChartSpec | null;
  meta: Record<string, any>;
}

export interface SessionDetail extends SessionInfo {
  profile: DataProfile | null;
  versions: VersionInfo[];
  messages: ApiMessage[];
}

export interface RowsPreview {
  columns: string[];
  dtypes: string[];
  rows: (string | null)[][];
  total_rows: number;
  offset: number;
  version: number;
}

export interface UploadResponse {
  status: "profiled" | "needs_sheet_choice";
  profile: DataProfile | null;
  sheets: string[] | null;
}

export interface ConfirmationPayload {
  action_id: string;
  tool: string;
  new_version: number;
  summary_key: string;
  summary_params: Record<string, unknown>;
  rows_before: number;
  rows_after: number;
  cols_before: number;
  cols_after: number;
}

export interface VersionCreatedPayload {
  version: number;
  parent_version: number;
  kind: string;
  summary_key: string;
  summary_params: Record<string, unknown>;
  row_count: number;
  col_count: number;
}

export interface ApiError {
  error: { key: string; params: Record<string, unknown> };
}
