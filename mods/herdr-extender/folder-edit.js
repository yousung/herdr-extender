// The dialog that makes a folder, or renames and colors one.
import { div } from "gpui-kit";
import { InputState, h_flex, v_flex } from "gpui-base";
import { closeOverlay, openOverlay } from "herdr";
import { MOD } from "./api.js";
import { COLORS, addFolder, changeFolders, filing, folders, paint, setFolder } from "./folders.js";
import { t } from "./i18n.js";
import { button, field, iconButton, input } from "./ui.js";

// `id`: the folder; none: a new one, with this `space` in it when there is one.
export const openFolderEditor = (options = {}) =>
  openOverlay({ mod: MOD, kind: "dialog", width: 400, props: { role: "folder-edit", ...options } });

export class FolderEditor {
  constructor(options) {
    this.options = options;
    this.problem = null;
    const folder = folders().list.find((f) => f.id === options.id);
    this.color = folder?.color ?? null;
    // The colors spaces have, and the folder's own when another mod gave it one.
    this.colors = [...new Set([null, ...Object.keys(COLORS), this.color])];
    this.name = InputState.new({ value: String(folder?.name ?? ""), placeholder: t("folders.name_hint") });
    this.name.on("submit", (_e, cx) => this.save(cx));
    this.name.focus();
  }

  close() { closeOverlay(this.options.overlay); }

  save(cx) {
    if (this.saving) return;
    const { id, space } = this.options, fields = { name: this.name.value().trim(), color: this.color };
    if (!fields.name) {
      this.problem = t("error.bad_field", { field: t("edit.name") });
      cx.notify();
      return;
    }
    this.saving = true;
    this.problem = null;
    cx.notify();
    cx.spawn(async (cx) => {
      let gone = false;
      this.problem = await changeFolders((data) => {
        if (!id) {
          const more = addFolder(data, { ...fields, folded: false });
          return space ? filing(space, more.list.at(-1).id)(more) : more;
        }
        gone = !data.list.some((f) => f.id === id);
        return setFolder(data, id, fields);
      }) ?? (gone ? t("folders.gone") : null);
      this.saving = false;
      if (this.problem) cx.notify();
      else this.close();
    });
  }

  render(c) {
    const swatch = (color) => h_flex().id(`folder-color-${color ?? "none"}`).size(28).flex_none().items_center().justify_center().rounded(8).border_2()
      .border_color(color === this.color ? c.foreground : "#00000000").cursor_pointer()
      .on_click((_e, cx) => { this.color = color; cx.notify(); })
      .child(div().size(18).rounded(5).bg(paint(c, color)));
    return v_flex().id("folder-edit").w_full().bg(c.popover).text_color(c.foreground)
      .child(h_flex().h(48).px(18).flex_none().items_center().border_b_1().border_color(c.border)
        .child(div().flex_1().text_size(14).font_semibold().child(this.options.id ? t("folders.edit") : t("folders.new")))
        .child(iconButton("folder-edit-close", c, "x", "", () => this.close())))
      .child(v_flex().p(18).gap(16)
        .child(field(c, t("edit.name"), h_flex().child(input(c, this.name))))
        .child(field(c, t("folders.color"), h_flex().flex_wrap().gap(4).children(this.colors.map(swatch))))
        .when(Boolean(this.problem), (el) => el.child(div().text_size(12).text_color(c.ansi1).child(this.problem))))
      .child(h_flex().h(58).px(18).gap(8).flex_none().items_center().justify_end().border_t_1().border_color(c.border)
        .child(button("folder-edit-cancel", c, { label: t("edit.cancel") }, () => this.close()))
        .child(button("folder-edit-save", c, { label: t("edit.save"), primary: true, disabled: Boolean(this.saving) }, (_e, cx) => this.save(cx))));
  }
}
