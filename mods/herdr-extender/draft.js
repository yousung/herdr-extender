// Text being edited over something that others may change too. No Herdr in here, so Node can test it.

// Unsaved text by key, so it's still there when the screen is closed and opened again. Several copies of a
// screen may be open: each entry is what was typed last, and only a copy that shows that text changes or drops it.
const unsaved = new Map();

export class Draft {
  // state: the text field, with value(), set_value() and on("change").
  constructor(key, make) {
    const kept = unsaved.get(key);
    this.key = key;
    this.kept = kept; // The entry this copy shows.
    this.base = kept?.base; // What is saved. undefined: not read yet; null: no such file.
    this.clash = kept?.clash ?? false; // It changed after the person began to type.
    this.unread = false; // It is there but can't be read, so it must not be saved over.
    this.state = make(kept?.text ?? "");
    this.state.on("change", (_e, cx) => { this.keep(true); cx.notify(); });
  }

  get dirty() { return this.state.value() !== (this.base ?? ""); }

  // typed: the person changed the text here, so it's a newer one than any other copy has.
  keep(typed = false) {
    const now = unsaved.get(this.key), mine = now !== undefined && now === this.kept;
    if (!this.dirty) {
      this.clash = false;
      if (mine) unsaved.delete(this.key);
      return;
    }
    const entry = { text: this.state.value(), base: this.base, clash: this.clash };
    if (mine && !typed) Object.assign(now, entry);
    else if (typed || !now) unsaved.set(this.key, this.kept = entry);
  }

  set(text) { this.state.set_value(text); this.keep(true); }

  // What is saved now. It replaces the text only when the person hasn't changed that.
  take(now) {
    this.unread = now === undefined;
    if (this.unread || now === this.base) return;
    const mine = this.dirty;
    this.base = now;
    if (mine) this.clash = true;
    else this.state.set_value(now ?? "");
    this.keep();
  }

  saved(text) { this.base = text; this.clash = false; this.keep(); }

  // Saves through write(text, expected), which refuses when the file isn't what was expected.
  // Answers "saved", "clash" (it changed: the person has to choose) or "failed".
  async save(write, read) {
    const text = this.state.value(), base = this.base;
    try {
      await write(text, base);
    } catch {
      this.take(await read().catch(() => undefined));
      return this.base === base ? "failed" : this.clash ? "clash" : "saved"; // "saved" when the file now says the same.
    }
    this.saved(text); // Only what was sent: what the person typed meanwhile is still unsaved.
    return "saved";
  }
}
