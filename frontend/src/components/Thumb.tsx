import { useEffect, useRef, useState } from "react";
import { api } from "../lib/api";
import type { LabelDocument } from "../lib/types";

/** Lazily rendered, exact label thumbnail (server-side render). */
export default function Thumb({ doc, variables, scale = 2 }: { doc: LabelDocument; variables?: Record<string, string>; scale?: number }) {
  const ref = useRef<HTMLDivElement>(null);
  const [src, setSrc] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [visible, setVisible] = useState(false);
  const key = JSON.stringify([doc, variables]);

  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const io = new IntersectionObserver(([e]) => { if (e.isIntersecting) { setVisible(true); io.disconnect(); } }, { rootMargin: "200px" });
    io.observe(el);
    return () => io.disconnect();
  }, []);

  useEffect(() => {
    if (!visible) return;
    let alive = true;
    api.preview(doc, variables ?? {}, scale).then((p) => alive && (setSrc(p.image), setErr(null)))
      .catch((e) => alive && setErr(e.message));
    return () => { alive = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [visible, key]);

  return (
    <div ref={ref} className="thumb">
      {src ? <img src={src} alt="" /> : err ? <span className="error small">{err}</span> : <span className="thumb-skeleton" />}
    </div>
  );
}
