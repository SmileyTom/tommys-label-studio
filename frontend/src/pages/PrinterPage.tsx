import { useEffect, useState } from "react";
import { CheckCircle2, Clock, Loader2, Pencil, RefreshCw, RotateCcw, XCircle, Ban, AlertTriangle, Send } from "lucide-react";
import { api, uid } from "../lib/api";
import { tapeOf, useEditor, useMeta } from "../lib/store";
import { cutFlags, cutModeOf, type Job, type Settings } from "../lib/types";
import { Field, NumberInput, Section, Segmented, Toggle } from "../components/fields";

const U = "unbekannt";

const JOB_STATUS: Record<string, { label: string; icon: React.ReactNode; cls: string }> = {
  queued: { label: "Wartet", icon: <Clock size={14} />, cls: "" },
  printing: { label: "Druckt", icon: <Loader2 size={14} className="spin" />, cls: "accent" },
  done: { label: "Gedruckt", icon: <CheckCircle2 size={14} />, cls: "ok" },
  sent: { label: "Gesendet", icon: <Send size={14} />, cls: "ok" },
  failed: { label: "Fehler", icon: <XCircle size={14} />, cls: "bad" },
  cancelled: { label: "Abgebrochen", icon: <Ban size={14} />, cls: "" },
  interrupted: { label: "Unterbrochen", icon: <AlertTriangle size={14} />, cls: "warn" },
};

export default function PrinterPage({ onOpenEditor, onToast }: { onOpenEditor: () => void; onToast: (m: string) => void }) {
  const status = useMeta((s) => s.status);
  const setMeta = useMeta((s) => s.setMeta);
  const [jobs, setJobs] = useState<Job[]>([]);
  const [total, setTotal] = useState(0);
  const [limit, setLimit] = useState(30);
  const [refreshing, setRefreshing] = useState(false);
  const load = useEditor((s) => s.load);

  const refreshJobs = () => api.jobs(limit).then((r) => { setJobs(r.items); setTotal(r.total); }).catch(() => {});
  useEffect(() => {
    refreshJobs();
    const active = jobs.some((j) => j.status === "queued" || j.status === "printing");
    const t = setInterval(refreshJobs, active ? 1000 : 4000);
    return () => clearInterval(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [limit, jobs.some((j) => j.status === "queued" || j.status === "printing")]);

  const refresh = async () => {
    setRefreshing(true);
    try { setMeta({ status: await api.status(true), statusError: null }); }
    catch (e) { setMeta({ statusError: (e as Error).message }); }
    finally { setRefreshing(false); }
  };

  const reprint = async (j: Job) => {
    try { await api.reprint(j.id, uid()); onToast("Erneut in die Warteschlange gestellt"); refreshJobs(); }
    catch (e) { onToast((e as Error).message); }
  };
  const openInEditor = async (j: Job) => {
    const full = await api.job(j.id);
    if (full.document) {
      load({ ...full.document, variables: { ...full.document.variables, ...(full.rows?.[0] ?? {}) } }, null);
      onOpenEditor();
    }
  };

  const r = status?.raster;
  const tape = status?.tape_key ? tapeOf(status.tape_key) : null;

  return (
    <div className="page">
      <header className="page-head">
        <div><h1>Drucker</h1><p className="muted">Live-Status per SNMP · Druck per Brother-Rasterprotokoll (TCP 9100)</p></div>
        <button className="btn" onClick={refresh} disabled={refreshing}><RefreshCw size={15} className={refreshing ? "spin" : ""} /> Aktualisieren</button>
      </header>

      <div className="dash-grid">
        <section className="card status-card">
          <div className={`big-status ${status?.online ? (r?.errors.length ? "bad" : status.busy ? "accent" : "ok") : "bad"}`}>
            <span className="pulse" />
            <div>
              <h2>{!status ? "Prüfe…" : !status.online ? "Offline" : r?.errors.length ? "Fehler" : status.busy ? "Druckt" : "Bereit"}</h2>
              <p className="muted">{status?.message ?? status?.host}</p>
            </div>
          </div>
          {r?.errors.map((e) => <p key={e.code} className="notice error">{e.message}</p>)}
          {r?.notices?.map((e) => <p key={e.code} className="notice small" title="Vom Drucker gemeldet, blockiert aber nicht">Hinweis des Druckers: {e.message} (unkritisch)</p>)}
          <dl className="kv">
            <dt>Modell</dt><dd>{status?.device ?? r?.model ?? U}</dd>
            <dt>Seriennummer</dt><dd>{status?.serial ?? U}</dd>
            <dt>Firmware</dt><dd>{status?.firmware ?? U}</dd>
            <dt>Stromversorgung</dt><dd>{r?.power ?? U}</dd>
            <dt>IP-Adresse</dt><dd>{status?.host ?? U}</dd>
            <dt>Druckport 9100</dt><dd>{status?.raw_port_open == null ? "nicht geprüft" : status.raw_port_open ? "offen" : "geschlossen"}</dd>
            <dt>Auflösung</dt><dd>360 × 360 dpi · hoch 360 × 720 dpi</dd>
          </dl>
        </section>

        <section className="card">
          <h2>Eingelegtes Band</h2>
          <div className="tape-visual" style={{ background: r?.tape_color_hex ?? "repeating-linear-gradient(45deg,#e5e5ea 0 6px,#f2f2f7 6px 12px)" }}>
            <span style={{ color: r?.text_color_hex ?? "#8e8e93" }}>{r?.media_width_mm ? `${r.media_width_mm} mm` : "?"}</span>
          </div>
          <dl className="kv">
            <dt>Breite</dt><dd>{r ? (r.media_width_mm ? `${r.media_width_mm} mm` : "kein Band") : U}</dd>
            <dt>Typ</dt><dd>{r?.media_type ?? U}</dd>
            <dt>Bandfarbe</dt><dd><Swatch hex={r?.tape_color_hex} />{r?.tape_color ?? U}</dd>
            <dt>Schriftfarbe</dt><dd><Swatch hex={r?.text_color_hex} />{r?.text_color ?? U}</dd>
            <dt>Bedruckbar</dt><dd>{tape ? `${tape.print_mm.toFixed(2)} mm (${tape.print_dots} Punkte)` : U}</dd>
          </dl>
          <p className="muted small">Band- und Schriftfarbe gibt die Kassette vor – sie lassen sich beim Drucken nicht ändern.</p>
          {r && <details className="more"><summary>Rohstatus (32 Byte)</summary><code className="raw">{r.raw_hex}</code></details>}
        </section>

        <SettingsCard onToast={onToast} />
      </div>

      <section className="card">
        <div className="card-head">
          <h2>Warteschlange & Verlauf</h2>
          <span className="muted small">{total} Aufträge</span>
        </div>
        <div className="job-list">
          {jobs.map((j) => {
            const st = JOB_STATUS[j.status] ?? { label: j.status, icon: null, cls: "" };
            return (
              <div key={j.id} className="job-row">
                <span className={`job-status ${st.cls}`}>{st.icon}{st.label}</span>
                <div className="job-main">
                  <strong>{j.title || "Etikett"}</strong>
                  <small className="muted">
                    {new Date(j.created_at * 1000).toLocaleString("de-DE", { dateStyle: "short", timeStyle: "short" })}
                    {" · "}{j.label_count} × {tapeOf(j.tape_mm ?? "")?.label ?? j.tape_mm}
                    {" · "}{((j.total_length_mm ?? 0) / 10).toFixed(1)} cm · {j.source}
                  </small>
                  {j.error && <small className="error">{j.error}</small>}
                </div>
                <div className="job-actions">
                  {j.status === "queued" && <button className="btn small" onClick={() => api.cancelJob(j.id).then(refreshJobs)}>Abbrechen</button>}
                  <button className="icon-btn" title="Im Editor öffnen" onClick={() => openInEditor(j)}><Pencil size={15} /></button>
                  {!["queued", "printing"].includes(j.status) &&
                    <button className="btn small" title="Erneut drucken" onClick={() => reprint(j)}><RotateCcw size={14} /> Nochmal</button>}
                </div>
              </div>
            );
          })}
          {!jobs.length && <p className="muted">Noch keine Druckaufträge.</p>}
        </div>
        {total > jobs.length && <button className="btn subtle" onClick={() => setLimit((l) => l + 50)}>Mehr laden</button>}
      </section>
    </div>
  );
}

function Swatch({ hex }: { hex?: string | null }) {
  return hex ? <span className="swatch" style={{ background: hex }} /> : null;
}

function SettingsCard({ onToast }: { onToast: (m: string) => void }) {
  const [s, setS] = useState<Settings | null>(null);
  const [busy, setBusy] = useState(false);
  const [calBusy, setCalBusy] = useState(false);
  useEffect(() => { api.settings().then(setS).catch(() => {}); }, []);
  if (!s) return <section className="card"><h2>Einstellungen</h2><p className="muted">Lade…</p></section>;
  const save = async () => {
    setBusy(true);
    try { setS(await api.saveSettings(s)); onToast("Einstellungen gespeichert"); useMeta.getState().setMeta({ status: await api.status(true) }); }
    catch (e) { onToast((e as Error).message); }
    finally { setBusy(false); }
  };
  const calibrate = async () => {
    setCalBusy(true);
    try {
      const r = await api.calibrate();
      onToast(`Kalibrierstreifen gedruckt: ${r.shifts.map((x) => (x > 0 ? `+${x}` : x)).join(" / ")}`);
    } catch (e) { onToast((e as Error).message); }
    finally { setCalBusy(false); }
  };
  const P = s.printer, D = s.defaults;
  return (
    <section className="card">
      <Section title="Verbindung">
        <Field label="Drucker-IP / Hostname" wide><input value={P.host} onChange={(e) => setS({ ...s, printer: { ...P, host: e.target.value } })} /></Field>
        <div className="grid2">
          <Field label="RAW-Port"><input inputMode="numeric" value={P.port} onChange={(e) => setS({ ...s, printer: { ...P, port: +e.target.value || 9100 } })} /></Field>
          <Field label="SNMP-Community"><input value={P.snmp_community} onChange={(e) => setS({ ...s, printer: { ...P, snmp_community: e.target.value } })} /></Field>
        </div>
      </Section>
      <Section title="Kalibrierung">
        <p className="muted small">Sitzt der Druck auf dem Band zu weit oben oder unten (z. B. bei Fremdkassetten), hier
          nachjustieren. Der Kalibrierstreifen zeigt mehrere Felder mit unterschiedlichem Versatz – den Wert des Felds
          mit gleich viel Rand oben und unten übernehmen.</p>
        <div className="grid2">
          <Field label="Vertikaler Versatz"><NumberInput value={P.vertical_offset ?? 0} min={-40} max={40} step={1} digits={0} unit="Pkt."
                   onChange={(v) => setS({ ...s, printer: { ...P, vertical_offset: Math.round(v) } })} /></Field>
          <Field label=" "><button className="btn" disabled={calBusy} onClick={calibrate}>Kalibrierstreifen drucken</button></Field>
        </div>
        <p className="muted small">1 Punkt ≈ 0,07 mm · positiv = nach unten · Streifen ≈ 5 cm Band</p>
      </Section>
      <Section title="Standard beim Drucken">
        <Field label="Schnitt" wide>
          <Segmented value={cutModeOf(D.auto_cut, D.half_cut)} onChange={(m) => setS({ ...s, defaults: { ...D, ...cutFlags(m) } })}
                     options={[{ value: "single", label: "Einzeln" }, { value: "tab", label: "Mit Lasche" },
                               { value: "strip", label: "Streifen" }, { value: "none", label: "Ohne" }]} />
        </Field>
        <Toggle checked={D.chain} onChange={(v) => setS({ ...s, defaults: { ...D, chain: v } })} label="Bandsparmodus (Kettendruck)" />
      </Section>
      <button className="btn primary" onClick={save} disabled={busy}>Speichern</button>
    </section>
  );
}
