// Same rule as the backend (app/captures.py): lowercase, starts with a letter or
// digit, then letters, digits, "_", ":", "." or "-", at most 40 characters.
const TAG_RE = /^[\p{L}\p{N}_][\p{L}\p{N}_:.-]{0,39}$/u;

export function cleanTag(raw) {
  const name = raw.trim().toLowerCase();
  return TAG_RE.test(name) ? name : null;
}
