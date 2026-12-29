// The dialog that sets the folder sent tasks run in, for one space and every bot.
import { div } from "gpui-kit";
import { InputState, h_flex, v_flex } from "gpui-base";
import { closeOverlay, exec, openOverlay, pickFolder, spaces } from "herdr";
import { MOD, call, change } from "./api.js";
import { t } from "./i18n.js";
import { button, failText, iconButton, input, message, tilde } from "./ui.js";

export const openWorkFolder = (space) =>
  openOverlay({ mod: MOD, kind: "dialog", modal: true, width: 580, height: 340, props: { role: "work-folder", space } });

// Asks for a folder and puts it in the field, unless another was asked for or the field was changed since.
export async function pickInto(view, field) {
  const before = field.value(), asked = view.asked = (view.asked ?? 0) + 1;
  const picked = await pickFolder();
  if (!picked || asked !== view.asked || field.value() !== before) return false;
  field.set_value(tilde(picked));
  return true;
}

export class WorkFolder {
  constructor(options, cx) {
    this.options = options;
    this.space = null;
    this.problem = null;
    this.sure = false;
    cx.spawn(async (cx) => {
      const data = await call("bots");
      const found = data.spaces?.find((s) => s.id === options.space);
      const error = data.error || (data.core_error && "core_failed") || (data.spaces_error && "spaces_error") || (!found && "target_missing") || (found.bot && "bot_target");
      if (error) this.problem = failText({ error, detail: data.detail });
      else await this.fill(found);
      cx.notify();
    });
  }

  async fill(space) {
    this.path = InputState.new({ value: tilde(space.work_folder), placeholder: "~/Projects/app" });
    this.path.on("change", (_e, cx) => { this.problem = null; cx.notify(); });
    this.path.on("submit", (_e, cx) => this.save(cx, this.path.value().trim()));
    if (space.work_folder) {
      const there = await exec("test", ["-d", space.work_folder]).catch(() => null);
      if (there?.code === 1) this.problem = t("error.folder_missing");
    }
    this.space = space;
  }

  close() { closeOverlay(this.options.overlay); }

  // An empty path clears it, which only the button that asks first may do.
  save(cx, path, clear = false) {
    if (this.saving) return;
    if (!path && !clear) { this.problem = t("error.bad_field", { field: t("edit.folder") }); return cx.notify(); }
    this.saving = true;
    this.problem = null;
    cx.notify();
    cx.spawn(async (cx) => {
      const result = await change("space-folder", this.space.id, path);
      this.saving = false;
      if (!result.error) return this.close();
      this.sure = false;
      this.problem = failText(result.detail === "folder" ? { ...result, detail: t("edit.folder") } : result);
      cx.notify();
    });
  }

  render(c) {
    const s = this.space;
    const name = s && (spaces().find((x) => x.id === s.id)?.name ?? s.name);
    const root = v_flex().id("work-folder").size_full().min_h(0).bg(c.popover).text_color(c.foreground)
      .child(h_flex().h(48).px(18).flex_none().items_center().border_b_1().border_color(c.border)
        .child(div().flex_1().min_w(0).truncate().text_size(14).font_semibold().child(s ? t("work.title", { name }) : t("edit.folder")))
        .child(iconButton("work-close", c, "x", "", () => this.close())));
    if (!s) return root.child(message(c, this.problem ?? ""));
    const busy = Boolean(this.saving), here = s.current_folder;
    return root
      .child(v_flex().flex_1().min_h(0).p(18).gap(12)
        .child(div().flex_none().text_size(12).text_color(c.muted).child(t("work.scope")))
        .child(h_flex().flex_none().gap(8).child(input(c, this.path)).child(button("work-browse", c, { label: t("edit.folder_choose") }, (_e, cx) =>
          cx.spawn(async (cx) => {
            if (await pickInto(this, this.path)) { this.problem = null; cx.notify(); }
          }))))
        .when(Boolean(this.problem), (el) => el.child(div().flex_none().text_size(12).text_color(c.ansi1).child(this.problem)))
        .child(h_flex().flex_none().child(button("work-here", c, { label: here ? t("work.here", { folder: tilde(here) }) : t("work.here_unknown"), name: "here", disabled: busy || !here },
          (_e, cx) => { this.path.set_value(tilde(here)); this.save(cx, tilde(here)); })))
        .child(div().flex_none().text_size(11.8).text_color(c.ansi3).child(t("work.full_access"))))
      .child(this.sure
        ? h_flex().px(18).py(14).gap(8).flex_none().items_center().border_t_1().border_color(c.border)
          .child(div().flex_1().min_w(0).text_size(12).text_color(c.ansi1).child(t("work.clear_sure")))
          .child(button("work-keep", c, { label: t("edit.cancel") }, (_e, cx) => { this.sure = false; cx.notify(); }))
          .child(button("work-clear-yes", c, { label: t("work.clear_yes"), disabled: busy }, (_e, cx) => this.save(cx, "", true)))
        : h_flex().h(58).px(18).gap(8).flex_none().items_center().border_t_1().border_color(c.border)
          .when(Boolean(s.work_folder), (el) => el.child(button("work-clear", c, { label: t("work.clear") }, (_e, cx) => { this.sure = true; cx.notify(); })))
          .child(div().flex_1())
          .child(button("work-cancel", c, { label: t("edit.cancel") }, () => this.close()))
          .child(button("work-save", c, { label: t("edit.save"), primary: true, disabled: busy }, (_e, cx) => this.save(cx, this.path.value().trim()))));
  }
}
