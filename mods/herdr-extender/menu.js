// The ⋯ menu of a routine. Deleting asks once more, in place.
import { div } from "gpui-kit";
import { h_flex, v_flex } from "gpui-base";
import { closeOverlay, notify } from "herdr";
import { change, errorText } from "./api.js";
import { t } from "./i18n.js";
import { openEditor } from "./screen.js";
import { icon } from "./ui.js";

export class Menu {
  constructor(options) {
    this.options = options;
    this.sure = false;
  }

  act(cx, ...args) {
    if (this.busy) return;
    this.busy = true;
    cx.spawn(async () => {
      // Closing first would cancel the command.
      const result = await change(...args);
      if (result.error) notify({ title: errorText(result), level: "error" });
      closeOverlay(this.options.overlay);
    });
  }

  render(c) {
    const { id, enabled, overlay } = this.options;
    const item = (key, name, label, action, color = c.foreground) =>
      h_flex().id(`item-${key}`).h(32).px(9).gap(10).rounded(7).items_center().text_color(color).cursor_pointer()
        .hover((s) => s.bg(c.hover)).on_click(action).child(icon(name, 14)).child(div().flex_1().child(label));
    return v_flex().id("routine-menu").w_full().p(5).bg(c.popover).text_size(12.8)
      .child(item("run", "play", t("menu.run"), (_e, cx) => this.act(cx, "run", id)))
      .child(item("edit", "pencil", t("menu.edit"), () => { closeOverlay(overlay); openEditor(id); }))
      .child(enabled
        ? item("pause", "pause", t("menu.pause"), (_e, cx) => this.act(cx, "disable", id))
        : item("resume", "clock", t("menu.resume"), (_e, cx) => this.act(cx, "enable", id)))
      .child(div().mx(7).my(4).h(1).bg(c.border))
      .child(item("delete", "trash", t(this.sure ? "menu.delete_sure" : "menu.delete"), (_e, cx) => {
        if (this.sure) return this.act(cx, "delete", id);
        this.sure = true;
        cx.notify();
      }, c.ansi1));
  }
}
