import { useEffect, useState, type ReactNode } from "react";

export function Field({ label, children, wide }: { label: string; children: ReactNode; wide?: boolean }) {
  return (
    <label className={`field ${wide ? "wide" : ""}`}>
      <span className="field-label">{label}</span>
      {children}
    </label>
  );
}

export function NumberInput({ value, onChange, step = 0.1, min, max, unit, digits = 1 }: {
  value: number; onChange: (v: number) => void; step?: number; min?: number; max?: number; unit?: string; digits?: number;
}) {
  const [text, setText] = useState(fmt(value, digits));
  const [focus, setFocus] = useState(false);
  useEffect(() => { if (!focus) setText(fmt(value, digits)); }, [value, focus, digits]);
  const commit = (t: string) => {
    const v = parseFloat(t.replace(",", "."));
    if (Number.isFinite(v)) onChange(clamp(v, min, max));
  };
  return (
    <span className="num">
      <input inputMode="decimal" value={text}
             onFocus={() => setFocus(true)}
             onBlur={() => { setFocus(false); commit(text); }}
             onChange={(e) => { setText(e.target.value); commit(e.target.value); }}
             onKeyDown={(e) => {
               if (e.key === "ArrowUp" || e.key === "ArrowDown") {
                 e.preventDefault();
                 const d = (e.key === "ArrowUp" ? 1 : -1) * step * (e.shiftKey ? 10 : 1);
                 const v = clamp(+(value + d).toFixed(4), min, max);
                 onChange(v);
                 setText(fmt(v, digits));
               }
               if (e.key === "Enter") (e.target as HTMLInputElement).blur();
             }} />
      {unit && <span className="unit">{unit}</span>}
    </span>
  );
}

const fmt = (v: number, d: number) => (Number.isFinite(v) ? String(+v.toFixed(d)) : "");
const clamp = (v: number, min?: number, max?: number) => Math.min(max ?? Infinity, Math.max(min ?? -Infinity, v));

export function Segmented<T extends string>({ value, options, onChange }: {
  value: T; options: { value: T; label: ReactNode; title?: string }[]; onChange: (v: T) => void;
}) {
  return (
    <div className="segmented" role="radiogroup">
      {options.map((o) => (
        <button key={o.value} type="button" role="radio" aria-checked={value === o.value} title={o.title}
                className={value === o.value ? "active" : ""} onClick={() => onChange(o.value)}>
          {o.label}
        </button>
      ))}
    </div>
  );
}

export function Toggle({ checked, onChange, label, hint }: {
  checked: boolean; onChange: (v: boolean) => void; label: ReactNode; hint?: ReactNode;
}) {
  return (
    <label className="toggle">
      <span className="toggle-text">
        <span>{label}</span>
        {hint && <small>{hint}</small>}
      </span>
      <input type="checkbox" checked={checked} onChange={(e) => onChange(e.target.checked)} />
      <span className="switch" aria-hidden />
    </label>
  );
}

export function Section({ title, children, actions }: { title: string; children: ReactNode; actions?: ReactNode }) {
  return (
    <section className="panel-section">
      <header><h3>{title}</h3>{actions}</header>
      {children}
    </section>
  );
}
