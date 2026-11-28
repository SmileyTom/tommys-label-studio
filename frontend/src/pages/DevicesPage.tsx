import { useEffect, useMemo, useState } from "react";
import { ExternalLink, Home, Pencil, Printer, RefreshCw, Search } from "lucide-react";
import PrintDialog from "../components/PrintDialog";
import Thumb from "../components/Thumb";
import { Toggle } from "../components/fields";
import { api, ApiError } from "../lib/api";
import { autoLength, placeholdersOf, tapeOf, useEditor, useMeta } from "../lib/store";
import type { HADevice, HAStatus, Template } from "../lib/types";

const DEVICE_FIELDS = ["name", "raum", "etage", "typ", "hersteller", "modell", "modell_id", "ip", "mac", "hostname",
  "url", "ha_url", "firmware", "seriennummer", "geraete_id"];
const PREVIEW_LIMIT = 8;
const PREFERRED = ["builtin-ha-device", "builtin-smarthome-mini", "builtin-smarthome", "builtin-netdev"];

export default function DevicesPage({ onOpenEditor }: { onOpenEditor: () => void }) {
  const [status, setStatus] = useState<HAStatus | null>(null);
  const [devices, setDevices] = useState<HADevice[]>([]);
  const [templates, setTemplates] = useState<Template[]>([]);
  const [templateId, setTemplateId] = useState<string>("builtin-ha-device");
  const [q, setQ] = useState("");
  const [area, setArea] = useState("");
  const [maker, setMaker] = useState("");
  const [onlyIp, setOnlyIp] = useState(false);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [printing, setPrinting] = useState(false);
  const loadedTape = useMeta((s) => s.status?.tape_key);
  const load = useEditor((s) => s.load);

  const fetchAll = async (refresh = false) => {
    setLoading(true);
    setError(null);
    try {
      const st = await api.haStatus();
      setStatus(st);
      if (st.configured) {
        const r = await api.haDevices(refresh);
        setDevices(r.items);
      }
    } catch (e) {
      setError((e as ApiError).message);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    fetchAll();
    api.templates().then((ts) => {
      setTemplates(ts);
      // prefer a device template that matches the loaded tape
      const match = PREFERRED.map((id) => ts.find((t) => t.id === id)).find((t) => t && t.document.tape === loadedTape);
      if (match) setTemplateId(match.id);
    }).catch(() => {});
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const areas = useMemo(() => [...new Set(devices.map((d) => d.area).filter(Boolean))].sort(), [devices]);
  const makers = useMemo(() => [...new Set(devices.map((d) => d.manufacturer).filter(Boolean))].sort(), [devices]);
  const shown = useMemo(() => {
    const needle = q.trim().toLowerCase();
    return devices.filter((d) =>
      (!area || d.area === area) && (!maker || d.manufacturer === maker) && (!onlyIp || d.ip) &&
      (!needle || [d.name, d.area, d.model, d.manufacturer, d.ip, d.mac, d.hostname].join(" ").toLowerCase().includes(needle)));
  }, [devices, q, area, maker, onlyIp]);

  const template = templates.find((t) => t.id === templateId);
  // device templates first: those whose placeholders are all device fields
  const sortedTemplates = useMemo(() => {
    const fits = (t: Template) => {
      const ph = placeholdersOf(t.document);
      return ph.length > 0 && ph.some((p) => ["name", "ip", "mac", "raum"].includes(p));
    };
    return [...templates.filter(fits), ...templates.filter((t) => !fits(t))];
  }, [templates]);

  const chosen = devices.filter((d) => selected.has(d.id));
  const rows = chosen.map((d) => d.variables);
  const unknownPh = template ? placeholdersOf(template.document).filter((p) => !DEVICE_FIELDS.includes(p)) : [];
  const missingIp = template && placeholdersOf(template.document).includes("ip") ? chosen.filter((d) => !d.ip).length : 0;
  const tapeMismatch = template && loadedTape && template.document.tape !== loadedTape;

  const toggle = (id: string, on: boolean) => setSelected((s) => { const n = new Set(s); if (on) n.add(id); else n.delete(id); return n; });
  const allShownSelected = shown.length > 0 && shown.every((d) => selected.has(d.id));

  const openInEditor = () => {
    if (!template || chosen.length !== 1) return;
    load({ ...template.document, variables: { ...template.document.variables, ...chosen[0].variables } },
         { id: template.id, name: `${template.name} – ${chosen[0].name}`, category: template.category, builtin: true });
    onOpenEditor();
  };

  if (status && !status.configured) return <NotConfigured />;

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <h1>Geräte</h1>
          <p className="muted">
            Aus Home Assistant{status?.version ? ` ${status.version}` : ""} · {devices.length} Geräte · Werte kommen direkt aus HA (nur lesend)
          </p>
        </div>
        <div className="row-actions">
          {status?.url && <a className="btn subtle" href={status.url} target="_blank" rel="noreferrer"><Home size={15} /> Home Assistant</a>}
          <button className="btn" onClick={() => fetchAll(true)} disabled={loading}>
            <RefreshCw size={15} className={loading ? "spin" : ""} /> Aktualisieren</button>
        </div>
      </header>

      {(error || (status && !status.connected)) && <p className="notice error">{error ?? status?.message}</p>}

      <div className="devices-layout">
        <section className="card devices-list">
          <div className="filters">
            <div className="search"><Search size={15} />
              <input placeholder="Name, Raum, Modell, IP, MAC…" value={q} onChange={(e) => setQ(e.target.value)} /></div>
            <select value={area} onChange={(e) => setArea(e.target.value)}>
              <option value="">Alle Räume</option>{areas.map((a) => <option key={a}>{a}</option>)}</select>
            <select value={maker} onChange={(e) => setMaker(e.target.value)}>
              <option value="">Alle Hersteller</option>{makers.map((m) => <option key={m}>{m}</option>)}</select>
            <Toggle checked={onlyIp} onChange={setOnlyIp} label="Nur mit IP" />
          </div>
          <div className="dev-table" role="table">
            <div className="dev-row head" role="row">
              <input type="checkbox" aria-label="Alle sichtbaren auswählen" checked={allShownSelected}
                     onChange={(e) => setSelected((s) => { const n = new Set(s); shown.forEach((d) => (e.target.checked ? n.add(d.id) : n.delete(d.id))); return n; })} />
              <span>Gerät</span><span>Raum</span><span>IP</span><span>MAC</span>
            </div>
            {loading && !devices.length && <p className="muted pad">Lade Geräte aus Home Assistant…</p>}
            {shown.map((d) => (
              <label key={d.id} className={`dev-row ${selected.has(d.id) ? "on" : ""}`} role="row">
                <input type="checkbox" checked={selected.has(d.id)} onChange={(e) => toggle(d.id, e.target.checked)} />
                <span className="dev-name"><strong>{d.name}</strong><small>{[d.manufacturer, d.model].filter(Boolean).join(" · ") || "—"}</small></span>
                <span>{d.area || <em className="muted">—</em>}</span>
                <span className="mono">{d.ip || <em className="muted">unbekannt</em>}</span>
                <span className="mono">{d.mac ? d.mac.toUpperCase() : <em className="muted">—</em>}</span>
              </label>
            ))}
            {!loading && !shown.length && <p className="muted pad">Keine Geräte gefunden.</p>}
          </div>
          <p className="muted small">{shown.length} angezeigt · {selected.size} ausgewählt
            {selected.size > 0 && <> · <button className="link" onClick={() => setSelected(new Set())}>Auswahl aufheben</button></>}</p>
        </section>

        <aside className="card devices-side">
          <h2>Etikett</h2>
          <select value={templateId} onChange={(e) => setTemplateId(e.target.value)}>
            {sortedTemplates.map((t) => (
              <option key={t.id} value={t.id}>{t.name} · {tapeOf(t.document.tape)?.label ?? t.document.tape}</option>))}
          </select>
          {tapeMismatch && <p className="notice warn small">Vorlage braucht {tapeOf(template!.document.tape)?.label}, eingelegt ist {tapeOf(loadedTape!)?.label}.</p>}
          {unknownPh.length > 0 && <p className="notice small">Nicht aus HA befüllt: {unknownPh.map((p) => `{{${p}}}`).join(", ")} – es gilt der Vorlagen-Standardwert.</p>}
          {missingIp > 0 && <p className="notice warn small">{missingIp} ausgewählte{missingIp > 1 ? "" : "s"} Gerät{missingIp > 1 ? "e haben" : " hat"} keine bekannte IP.</p>}

          {template && chosen.length === 0 && (
            <>
              <Thumb doc={template.document} />
              <p className="muted small">Geräte links auswählen. Verfügbare Felder: {DEVICE_FIELDS.slice(0, 10).map((f) => <code key={f}>{`{{${f}}}`}</code>)}</p>
            </>
          )}
          <div className="dev-previews">
            {template && chosen.slice(0, PREVIEW_LIMIT).map((d) => (
              <div key={d.id} className="dev-preview">
                <Thumb doc={template.document} variables={d.variables} />
                <small>{d.name}{d.url && <a href={d.url} target="_blank" rel="noreferrer" title={d.url}><ExternalLink size={11} /></a>}</small>
              </div>
            ))}
            {chosen.length > PREVIEW_LIMIT && <p className="muted small">+ {chosen.length - PREVIEW_LIMIT} weitere</p>}
          </div>
          <div className="row-actions">
            <button className="btn primary" disabled={!chosen.length || !template} onClick={() => setPrinting(true)}>
              <Printer size={16} /> {chosen.length > 1 ? `${chosen.length} Etiketten drucken` : "Drucken"}</button>
            <button className="btn" disabled={chosen.length !== 1} onClick={openInEditor} title="Ein Gerät auswählen">
              <Pencil size={15} /> Im Editor anpassen</button>
          </div>
        </aside>
      </div>

      {printing && template && (
        <PrintDialog document={template.document} rows={rows} source="homeassistant" templateId={template.id}
                     title={`HA: ${chosen.slice(0, 3).map((d) => d.name).join(", ")}${chosen.length > 3 ? " …" : ""}`}
                     labelLengthMm={autoLength(template.document)} onClose={() => setPrinting(false)} />
      )}
    </div>
  );
}

function NotConfigured() {
  return (
    <div className="page">
      <header className="page-head"><div><h1>Geräte</h1><p className="muted">Etiketten direkt aus Home Assistant</p></div></header>
      <section className="card setup">
        <h2><Home size={18} /> Home Assistant verbinden</h2>
        <p>Label Studio liest Geräte, Räume, IP- und MAC-Adressen nur lesend aus Home Assistant. Die Verbindung wird aus
          Sicherheitsgründen ausschließlich in der Server-Konfiguration eingerichtet, nicht hier in der App.</p>
        <ol>
          <li>In Home Assistant: <strong>Profil → Sicherheit → Langlebige Zugangstoken → Token erstellen</strong> (z. B. „Label Studio“).</li>
          <li>In der Konfiguration von Label Studio setzen und den Container neu starten:
            <pre>{`LS_HA_URL=http://homeassistant.local:8123
LS_HA_TOKEN=<token>
# optional: Basis-URL für Links auf Etiketten
LS_HA_PUBLIC_URL=https://ha.example.org`}</pre>
          </li>
        </ol>
        <p className="muted small">Tipp: Für mehr Sicherheit einen eigenen HA-Benutzer ohne Administratorrechte anlegen und dessen Token verwenden.</p>
      </section>
    </div>
  );
}
