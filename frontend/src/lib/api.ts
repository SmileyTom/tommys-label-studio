import type {
  Asset, HADevice, HAStatus, FontInfo, Job, LabelDocument, Preview, PrinterStatus, Settings, Tape, Template,
} from "./types";

// Relative base: works at "/" and behind Apache under "/labels/".
const BASE = "api/";
const TOKEN_KEY = "labelstudio.token";

export class ApiError extends Error {
  status: number;
  elementId?: string;
  code?: string;
  constructor(message: string, status: number, elementId?: string, code?: string) {
    super(message);
    this.status = status;
    this.elementId = elementId;
    this.code = code;
  }
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers = new Headers(init.headers);
  const token = localStorage.getItem(TOKEN_KEY);
  if (token) headers.set("Authorization", `Bearer ${token}`);
  if (init.body && !(init.body instanceof FormData)) headers.set("Content-Type", "application/json");
  let res: Response;
  try {
    res = await fetch(BASE + path, { ...init, headers });
  } catch {
    throw new ApiError("Label-Studio-Server nicht erreichbar", 0);
  }
  if (res.status === 204) return undefined as T;
  const text = await res.text();
  const body = text ? JSON.parse(text) : undefined;
  if (!res.ok) {
    if (res.status === 401) {
      const t = window.prompt("Diese Label-Studio-Instanz ist geschützt. API-Token eingeben:");
      if (t) {
        localStorage.setItem(TOKEN_KEY, t);
        return request(path, init);
      }
    }
    const d = body?.detail;
    const msg = typeof d === "string" ? d : d?.message ?? (Array.isArray(d) ? d.map((x) => x.msg).join("; ") : res.statusText);
    throw new ApiError(msg, res.status, d?.element_id, d?.code);
  }
  return body as T;
}

const post = <T>(path: string, body?: unknown) =>
  request<T>(path, { method: "POST", body: body === undefined ? undefined : JSON.stringify(body) });

export const api = {
  app: () => request<{ name: string; version: string }>("app"),
  tapes: () => request<Tape[]>("tapes"),
  fonts: () => request<FontInfo[]>("fonts"),
  fontUrl: (file: string) => `${BASE}fonts/file/${file}`,
  icons: (q: string) => request<{ name: string }[]>(`icons?q=${encodeURIComponent(q)}&limit=160`),
  iconUrl: (name: string, size = 48) => `${BASE}icons/${name}.png?size=${size}`,
  status: (refresh = false) => request<PrinterStatus>(`printer/status${refresh ? "?refresh=true" : ""}`),
  settings: () => request<Settings>("settings"),
  calibrate: (shifts?: number[]) => post<{ shifts: number[]; current: number; length_mm: number }>("printer/calibrate", { shifts }),
  saveSettings: (s: Partial<Settings>) => request<Settings>("settings", { method: "PUT", body: JSON.stringify(s) }),
  preview: (document: LabelDocument, variables: Record<string, string> = {}, scale = 3, signal?: AbortSignal) =>
    request<Preview>("render/preview", { method: "POST", body: JSON.stringify({ document, variables, scale }), signal }),
  adapt: (document: LabelDocument, tape: string) => post<LabelDocument>("render/adapt", { document, tape }),
  templates: () => request<Template[]>("templates"),
  template: (id: string) => request<Template>(`templates/${id}`),
  createTemplate: (t: Partial<Template>) => post<Template>("templates", t),
  updateTemplate: (id: string, t: Partial<Template>) =>
    request<Template>(`templates/${id}`, { method: "PUT", body: JSON.stringify(t) }),
  duplicateTemplate: (id: string) => post<Template>(`templates/${id}/duplicate`),
  deleteTemplate: (id: string) => request<void>(`templates/${id}`, { method: "DELETE" }),
  restoreTemplates: () => post<void>("templates/restore-builtin"),
  print: (body: {
    document?: LabelDocument; template_id?: string; variables?: Record<string, string>;
    rows?: Record<string, string>[]; copies: number; auto_cut: boolean; half_cut: boolean; chain: boolean;
    request_id: string; title?: string; source: string;
  }) => post<{ job: Job; duplicate: boolean }>("print", body),
  jobs: (limit = 50, offset = 0) => request<{ items: Job[]; total: number }>(`jobs?limit=${limit}&offset=${offset}`),
  job: (id: string) => request<Job>(`jobs/${id}`),
  reprint: (id: string, requestId: string) => post<{ job: Job; duplicate: boolean }>(`jobs/${id}/reprint?request_id=${requestId}`),
  cancelJob: (id: string) => request<void>(`jobs/${id}`, { method: "DELETE" }),
  parseCsv: (file: File) => {
    const fd = new FormData();
    fd.append("file", file);
    return request<{ columns: string[]; rows: Record<string, string>[]; delimiter: string }>("batch/parse-csv", {
      method: "POST", body: fd,
    });
  },
  haStatus: () => request<HAStatus>("ha/status"),
  aiStatus: () => request<{ available: boolean; message?: string; entity_id?: string }>("ai/status"),
  aiGenerate: (prompt: string, tape: string) => post<{
    name: string; document: LabelDocument; rows: Record<string, string>[]; warnings: string[]; fixes: string[]; attempts: number;
  }>("ai/generate", { prompt, tape }),
  haDevices: (refresh = false) => request<{ items: HADevice[]; version: string }>(`ha/devices${refresh ? "?refresh=true" : ""}`),
  assets: () => request<Asset[]>("assets"),
  assetUrl: (id: string) => `${BASE}assets/${id}`,
  uploadAsset: (file: Blob, name: string) => {
    const fd = new FormData();
    fd.append("file", file, name);
    return request<Asset>("assets", { method: "POST", body: fd });
  },
};

export const uid = () =>
  (crypto.randomUUID?.() ?? `${Date.now().toString(36)}${Math.random().toString(36).slice(2)}`).replace(/-/g, "");
