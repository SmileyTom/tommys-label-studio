import { useEffect, useMemo, useRef, useState } from "react";
import { CheckCircle2, Loader2, Printer, Scissors, X, XCircle } from "lucide-react";
import { api, ApiError, uid } from "../lib/api";
import { tapeOf, useMeta } from "../lib/store";
import { cutFlags, cutModeOf, type CutMode, type Job, type LabelDocument, type Settings } from "../lib/types";
import { Field, NumberInput, Segmented, Toggle } from "./fields";

const STATUS_TEXT: Record<string, string> = {
  queued: "In der Warteschlange…", printing: "Wird gedruckt…", done: "Gedruckt", sent: "An Drucker gesendet",
  failed: "Fehlgeschlagen", cancelled: "Abgebrochen", interrupted: "Unterbrochen",
};

export default function PrintDialog({ document, rows, title, templateId, labelLengthMm, onClose, source = "ui" }: {
  document: LabelDocument; rows?: Record<string, string>[]; title?: string; templateId?: string | null;
  labelLengthMm: number; onClose: () => void; source?: string;
}) {
  const status = useMeta((s) => s.status);
  const [settings, setSettings] = useState<Settings | null>(null);
  const [copies, setCopies] = useState(1);
  const [cut, setCut] = useState<CutMode>("single");
  const [chain, setChain] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [job, setJob] = useState<Job | null>(null);
  const [dupNote, setDupNote] = useState(false);
  const requestId = useRef(uid());   // one id per dialog → double clicks never print twice

  useEffect(() => {
    api.settings().then((s) => {
      setSettings(s);
      setCut(cutModeOf(s.defaults.auto_cut, s.defaults.half_cut));
      setChain(s.defaults.chain);
    }).catch(() => {});
  }, []);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape" && !busy) onClose(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [busy, onClose]);

  // poll job progress
  useEffect(() => {
    if (!job || ["done", "failed", "cancelled", "sent", "interrupted"].includes(job.status)) return;
    const t = setTimeout(() => api.job(job.id).then(setJob).catch(() => {}), 700);
    return () => clearTimeout(t);
  }, [job]);

  const labels = (rows?.length ?? 1) * copies;
  const tape = tapeOf(document.tape);
  const loaded = status?.tape_key;
  const mismatch = status?.raster && loaded !== document.tape && tape?.family === "tze";
  const errors = status?.raster?.errors ?? [];
  const usage = useMemo(() => labels * labelLengthMm, [labels, labelLengthMm]);

  const submit = async () => {
    setBusy(true);
    setError(null);
    try {
      const r = await api.print({ document, rows, copies, ...cutFlags(cut), chain,
                                  request_id: requestId.current, title, source, template_id: templateId ?? undefined });
      setJob(r.job);
      setDupNote(r.duplicate);
    } catch (e) {
      setError((e as ApiError).message);
    } finally {
      setBusy(false);
    }
  };

  const finished = job && ["done", "sent"].includes(job.status);
  const failed = job && ["failed", "cancelled", "interrupted"].includes(job.status);

  return (
    <div className="modal-backdrop" onPointerDown={(e) => { if (e.target === e.currentTarget && !busy) onClose(); }}>
      <div className="modal" role="dialog" aria-label="Drucken">
        <header className="modal-head">
          <h2><Printer size={18} /> Drucken</h2>
          <button className="icon-btn" onClick={onClose} aria-label="Schließen"><X size={18} /></button>
        </header>

        {!job && (
          <>
            <div className="print-check">
              <Check ok={!!status?.online} label={status?.online ? `${status.device ?? "Drucker"} erreichbar` : "Drucker nicht erreichbar"}
                     detail={status?.online ? status.host : status?.message ?? undefined} />
              <Check ok={!mismatch && !!loaded} unknown={!status?.raster}
                     label={!status?.raster ? "Eingelegtes Band unbekannt" : mismatch
                       ? `Eingelegt: ${loaded ? tapeOf(loaded)?.label : "kein passendes Band"} – Etikett braucht ${tape?.label}`
                       : `${tape?.label} eingelegt`}
                     detail={status?.raster ? [status.raster.media_type, status.raster.tape_color, status.raster.text_color && `Schrift ${status.raster.text_color}`].filter(Boolean).join(" · ") : "Der Drucker prüft die Breite trotzdem selbst"} />
              {errors.map((e) => <Check key={e.code} ok={false} label={e.message} />)}
            </div>

            <div className="grid2">
              <Field label="Exemplare"><NumberInput value={copies} min={1} max={99} step={1} digits={0}
                                                     onChange={(v) => setCopies(Math.round(v))} /></Field>
              <Field label="Bandverbrauch"><span className="readonly">≈ {(usage / 10).toFixed(1)} cm</span></Field>
            </div>
            {rows && rows.length > 1 && <p className="muted small">{rows.length} Datensätze × {copies} = {labels} Etiketten</p>}

            <Field label="Schnitt" wide>
              <Segmented value={cut} onChange={setCut} options={[
                { value: "single", label: <><Scissors size={13} /> Einzeln</>, title: "Jedes Etikett wird ganz abgeschnitten" },
                { value: "tab", label: "Mit Lasche", title: "Einzeln abgeschnitten, mit vorgeschnittener Abziehlasche (Halbschnitt)" },
                { value: "strip", label: "Streifen", title: "Zusammenhängender Streifen, Halbschnitt zwischen den Etiketten, am Ende ganz geschnitten" },
                { value: "none", label: "Ohne", title: "Kein Schnitt" }]} />
            </Field>
            <p className="muted small">{{ single: "Jedes Etikett wird einzeln abgeschnitten.",
              tab: "Einzeln abgeschnitten, jeweils mit vorgeschnittener Abziehlasche – leichter abzuziehen.",
              strip: "Ein zusammenhängender Streifen; zwischen den Etiketten ist nur die Oberfolie geschnitten.",
              none: "Kein Schnitt – das Band bleibt am Drucker, zum Abtrennen von Hand." }[cut]}</p>
            <Toggle checked={chain} onChange={setChain} label="Bandsparmodus (Kettendruck)"
                    hint="Kein Vorschub nach dem letzten Etikett – spart ca. 2,5 cm Vorlauf beim nächsten Druck. Das letzte Etikett kommt erst mit dem nächsten Auftrag heraus." />
            {labelLengthMm < 27 && <p className="notice small">Hinweis: Laut Brother-Doku gibt das Gerät mechanisch mindestens ca. 27 mm Band pro Auftrag aus.</p>}

            {error && <p className="notice error">{error}</p>}
            <footer className="modal-foot">
              <button className="btn" onClick={onClose}>Abbrechen</button>
              <button className="btn primary" disabled={busy || errors.length > 0 || !!mismatch} onClick={submit}>
                {busy ? <Loader2 className="spin" size={16} /> : <Printer size={16} />}
                {labels > 1 ? `${labels} Etiketten drucken` : "Drucken"}
              </button>
            </footer>
            {settings && <p className="muted small center">Drucker {settings.printer.host}</p>}
          </>
        )}

        {job && (
          <div className="job-progress">
            {finished ? <CheckCircle2 size={44} className="ok" /> : failed ? <XCircle size={44} className="bad" /> : <Loader2 size={44} className="spin" />}
            <h3>{STATUS_TEXT[job.status] ?? job.status}</h3>
            {dupNote && <p className="notice">Dieser Auftrag wurde gerade schon gesendet – es wurde kein zweites Mal gedruckt.</p>}
            {job.status === "sent" && <p className="muted small">Der Drucker hat die Daten angenommen; der Abschluss konnte nicht per Status bestätigt werden.</p>}
            {job.error && <p className="notice error">{job.error}</p>}
            <p className="muted small">{job.label_count} Etikett{job.label_count > 1 ? "en" : ""} · ≈ {((job.total_length_mm ?? 0) / 10).toFixed(1)} cm</p>
            <footer className="modal-foot">
              {failed && <button className="btn" onClick={() => { setJob(null); requestId.current = uid(); }}>Erneut versuchen</button>}
              <button className="btn primary" onClick={onClose}>Fertig</button>
            </footer>
          </div>
        )}
      </div>
    </div>
  );
}

function Check({ ok, unknown, label, detail }: { ok: boolean; unknown?: boolean; label: string; detail?: string }) {
  return (
    <div className={`check ${unknown ? "unknown" : ok ? "ok" : "bad"}`}>
      <span className="check-dot" />
      <div><div>{label}</div>{detail && <small>{detail}</small>}</div>
    </div>
  );
}
