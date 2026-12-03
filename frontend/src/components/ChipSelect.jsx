// options: array of strings, or { value, label } objects
export default function ChipSelect({ label, options, values, onChange }) {
  const norm = options.map((o) => (typeof o === "string" ? { value: o, label: o } : o));
  const toggle = (v) => onChange(values.includes(v) ? values.filter((x) => x !== v) : [...values, v]);
  return (
    <div className="field">
      <span className="field-label">{label}</span>
      <div className="chips">
        {norm.map((o) => (
          <button
            type="button"
            key={o.value}
            className={"chip" + (values.includes(o.value) ? " on" : "")}
            aria-pressed={values.includes(o.value)}
            onClick={() => toggle(o.value)}
          >
            {o.label}
          </button>
        ))}
      </div>
    </div>
  );
}
