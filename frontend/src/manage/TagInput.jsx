import { useId, useState } from "react";
import { cleanTag } from "../shared/tags.js";

export default function TagInput({ value, onChange, suggestions = [], placeholder = "Add tag" }) {
  const [text, setText] = useState("");
  const [invalid, setInvalid] = useState(false);
  const listId = useId();

  const add = (raw) => {
    if (!raw.trim()) return;
    const name = cleanTag(raw);
    if (!name) {
      setInvalid(true);
      return;
    }
    if (!value.includes(name)) onChange([...value, name]);
    setText("");
    setInvalid(false);
  };

  const onKeyDown = (event) => {
    if (event.key === "Enter" || event.key === ",") {
      event.preventDefault();
      add(text);
    } else if (event.key === "Backspace" && !text && value.length) {
      onChange(value.slice(0, -1));
    }
  };

  return (
    <div className={`tag-input${invalid ? " invalid" : ""}`}>
      {value.map((name) => (
        <span key={name} className="tag removable">
          {name}
          <button type="button" aria-label={`Remove ${name}`} onClick={() => onChange(value.filter((t) => t !== name))}>
            ×
          </button>
        </span>
      ))}
      <input
        list={listId}
        value={text}
        placeholder={placeholder}
        onChange={(event) => {
          setInvalid(false);
          // Picking a suggestion from the datalist fills the whole name at once.
          const next = event.target.value;
          if (suggestions.includes(next) && next.length - text.length > 1) add(next);
          else setText(next);
        }}
        onKeyDown={onKeyDown}
        onBlur={() => add(text)}
      />
      <datalist id={listId}>
        {suggestions
          .filter((name) => !value.includes(name))
          .map((name) => (
            <option key={name} value={name} />
          ))}
      </datalist>
    </div>
  );
}
