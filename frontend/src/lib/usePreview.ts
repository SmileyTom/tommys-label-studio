import { useEffect, useRef, useState } from "react";
import { api, ApiError } from "./api";
import type { LabelDocument, Preview } from "./types";

/** Server-rendered, pixel-exact preview. Debounced; stale requests are aborted. */
export function usePreview(doc: LabelDocument | null, variables: Record<string, string> = {}, scale = 3, delay = 50) {
  const [preview, setPreview] = useState<Preview | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);
  const ctrl = useRef<AbortController | null>(null);
  const key = doc ? JSON.stringify([doc, variables, scale]) : "";

  useEffect(() => {
    if (!doc) return;
    const t = setTimeout(async () => {
      ctrl.current?.abort();
      const c = new AbortController();
      ctrl.current = c;
      setBusy(true);
      try {
        const p = await api.preview(doc, variables, scale, c.signal);
        if (!c.signal.aborted) { setPreview(p); setError(null); }
      } catch (e) {
        if (!c.signal.aborted && (e as Error).name !== "AbortError") setError(e as ApiError);
      } finally {
        if (!c.signal.aborted) setBusy(false);
      }
    }, delay);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);

  return { preview, error, busy };
}
