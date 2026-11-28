// Mirrors backend/app/render/model.py – units are millimetres, origin = top-left of the physical label.

interface Base {
  id: string;
  name?: string | null;
  x: number;
  y: number;
  w: number;
  h: number;
  rotation: number;
  locked?: boolean;
  hidden?: boolean;
  color: "ink" | "paper";
}

export interface TextEl extends Base {
  type: "text";
  text: string;
  font: string;
  weight: number;
  italic: boolean;
  size_pt: number;
  align: "left" | "center" | "right";
  valign: "top" | "middle" | "bottom";
  line_height: number;
  letter_spacing: number;
  fit: "none" | "shrink" | "fill";
  uppercase: boolean;
}
export interface RectEl extends Base {
  type: "rect";
  stroke_mm: number;
  fill: boolean;
  radius_mm: number;
  style: "solid" | "dashed" | "dotted" | "double";
}
export interface EllipseEl extends Base {
  type: "ellipse";
  stroke_mm: number;
  fill: boolean;
}
export interface QrEl extends Base {
  type: "qr";
  data: string;
  ecc: "L" | "M" | "Q" | "H";
}
export interface BarcodeEl extends Base {
  type: "barcode";
  data: string;
  symbology: "code128" | "code39" | "ean13" | "ean8" | "upca" | "itf";
  show_text: boolean;
}
export interface ImageEl extends Base {
  type: "image";
  asset_id: string;
  mode: "threshold" | "dither";
  threshold: number;
  invert: boolean;
  fit: "contain" | "cover" | "stretch";
}
export interface IconEl extends Base {
  type: "icon";
  icon: string;
  filled: boolean;
  weight: number;
}
export interface LineEl {
  type: "line";
  id: string;
  name?: string | null;
  x: number;
  y: number;
  x2: number;
  y2: number;
  stroke_mm: number;
  style: "solid" | "dashed" | "dotted";
  locked?: boolean;
  hidden?: boolean;
  color: "ink" | "paper";
}

export type BoxEl = TextEl | RectEl | EllipseEl | QrEl | BarcodeEl | ImageEl | IconEl;
export type Element = BoxEl | LineEl;
export type ElementType = Element["type"];

export interface LabelDocument {
  version: number;
  tape: string;
  length_mm: number | null;
  margin_mm: number;
  high_res: boolean;
  elements: Element[];
  variables: Record<string, string>;
}

export interface Tape {
  key: string;
  label: string;
  width_mm: number;
  family: string;
  width_dots: number;
  print_dots: number;
  offset_dots: number;
  print_mm: number;
  offset_mm: number;
  physical_mm: number;
}

export interface FontInfo {
  name: string;
  category: string;
  weights: [number, number];
  italic: boolean;
  file: string;
  italic_file: string | null;
}

export interface PrinterError {
  code: string;
  message: string;
}

export interface PrinterStatus {
  host: string;
  checked_at: number;
  online: boolean;
  raw_port_open: boolean | null;
  snmp_ok: boolean;
  device: string | null;
  serial: string | null;
  firmware: string | null;
  hr_status: string | null;
  media_name: string | null;
  tape_key: string | null;
  message: string | null;
  busy: boolean;
  capabilities: Record<string, unknown>;
  raster: null | {
    raw_hex: string;
    model: string | null;
    power: string | null;
    errors: PrinterError[];
    notices?: PrinterError[];
    media_width_mm: number | null;
    media_type: string | null;
    tape_color: string | null;
    tape_color_hex: string | null;
    text_color: string | null;
    text_color_hex: string | null;
    printing: boolean;
  };
  queue: { current: string | null; queued: number };
}

export interface Preview {
  image: string;
  width_px: number;
  height_px: number;
  total_length_mm: number;
  print_length_mm: number;
  raster_lines: number;
  warnings: string[];
  placeholders: string[];
  tape_color: string;
  text_color: string;
}

export interface Template {
  id: string;
  name: string;
  category: string;
  description: string;
  builtin: number;
  favorite: boolean;
  tags: string[];
  document: LabelDocument;
  created_at: number;
  updated_at: number;
}

export type JobStatus = "queued" | "printing" | "done" | "sent" | "failed" | "cancelled" | "interrupted";

export interface Job {
  id: string;
  request_id: string | null;
  created_at: number;
  updated_at: number;
  status: JobStatus;
  source: string;
  title: string;
  template_id: string | null;
  label_count: number;
  tape_mm: string | null;
  total_length_mm: number | null;
  error: string | null;
  error_code: string | null;
  finished_at: number | null;
  reprint_of: string | null;
  options: { copies: number; auto_cut: boolean; half_cut: boolean; chain: boolean };
  document?: LabelDocument;
  rows?: Record<string, string>[];
}

export interface Settings {
  printer: { host: string; port: number; snmp_community: string; bind_interface: string | null; vertical_offset: number };
  defaults: { tape: string; margin_mm: number; auto_cut: boolean; half_cut: boolean; chain: boolean };
}

export interface HADevice {
  id: string;
  name: string;
  area: string;
  floor: string;
  manufacturer: string;
  model: string;
  firmware: string;
  serial: string;
  mac: string;
  ip: string;
  hostname: string;
  url: string;
  ha_url: string;
  integrations: string[];
  labels: string[];
  merged_ids: string[];
  variables: Record<string, string>;
}

export interface HAStatus {
  configured: boolean;
  connected: boolean;
  url?: string;
  version?: string;
  device_count?: number;
  message?: string;
}

export interface Asset {
  id: string;
  filename: string;
  width: number;
  height: number;
}

export type CutMode = "single" | "tab" | "strip" | "none";
export const cutModeOf = (auto: boolean, half: boolean): CutMode =>
  auto ? (half ? "tab" : "single") : half ? "strip" : "none";
export const cutFlags = (m: CutMode) => ({ auto_cut: m === "single" || m === "tab", half_cut: m === "tab" || m === "strip" });
