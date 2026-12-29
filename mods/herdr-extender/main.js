// Routines, bots and folders for spaces. One mod, a part per props.role:
//   (none)       the Routines screen       toggle       its button, for a layout's tab row
//   menu         a routine's ⋯ menu        edit         the dialog that makes or edits one
//   output       what a finished run left
//   bots         the Bots screen           bots-toggle  its button
//   bot          one bot, beside its chat  bot-edit     a new bot, and its settings
//   work-folder  where sent tasks run in a space
//   spaces       the sidebar's spaces      folder-edit  a folder's name and colour
//   folder-menu  space-menu                their right-click menus
import { View, div } from "gpui-kit";
import { h_flex, v_flex } from "gpui-base";
import { checking, props, run, theme, window } from "herdr";
import { MOD, call } from "./api.js";
import { BotEditor } from "./bot-edit.js";
import { BotPanel, Bots, BotsToggle } from "./bots.js";
import { Editor } from "./editor.js";
import { FolderEditor } from "./folder-edit.js";
import { FolderMenu, SpaceMenu } from "./folder-menu.js";
import { loadLocales, t } from "./i18n.js";
import { Menu } from "./menu.js";
import { Output } from "./output.js";
import { Screen } from "./screen.js";
import { SpaceList } from "./spaces.js";
import { icon, needsPerson, reread } from "./ui.js";
import { WorkFolder } from "./work-folder.js";

class Toggle {
  constructor(_options, cx) {
    this.waiting = 0;
    this.count(cx);
    cx.timer.every(30000, (cx) => { if (window()?.visible !== false) this.count(cx); });
  }

  count(cx) {
    reread(this, cx, async () => {
      const data = await call("list");
      if (!data.error) this.waiting = data.routines.filter((r) => needsPerson(r.last_run)).length;
    });
  }

  render(c) {
    return h_flex().size_full().items_center().justify_center().child(
      h_flex().id("routines-toggle").h(26).px(8).gap(6).items_center().rounded(6).text_size(12.3).text_color(c.muted).cursor_pointer()
        .hover((s) => s.bg(c.hover)).on_mouse_down("left", (_e, cx) => cx.stop_propagation())
        .on_click(() => run("mod.open", { name: MOD }))
        .child(icon("clock", 14)).child(t("routines.title"))
        .when(this.waiting > 0, (el) => el.child(h_flex().h(16).px(5).items_center().rounded(8).bg(c.blocked).text_color(c.background).text_size(10.5).font_semibold().child(String(this.waiting)))));
  }
}

const PARTS = {
  toggle: Toggle, menu: Menu, edit: Editor, output: Output,
  bots: Bots, "bots-toggle": BotsToggle, bot: BotPanel, "bot-edit": BotEditor, "work-folder": WorkFolder,
  spaces: SpaceList, "folder-menu": FolderMenu, "space-menu": SpaceMenu, "folder-edit": FolderEditor,
};
// These sit in the window itself, so nothing may flash behind them while they load.
const IN_LAYOUT = ["toggle", "bots-toggle", "spaces"];

export default class HerdrExtender extends View {
  init(_props, cx) {
    this.part = null;
    const options = props() ?? {};
    if (checking()) return; // A check runs commands for real.
    cx.spawn(async (cx) => {
      await loadLocales();
      this.part = new (PARTS[options.role] ?? Screen)(options, cx);
      cx.notify();
    });
  }

  render() {
    const c = theme(), role = props()?.role;
    return this.part ? this.part.render(c) : v_flex().size_full().min_h(20).bg(role === "spaces" ? c.chrome : IN_LAYOUT.includes(role) ? "#00000000" : c.popover);
  }
}
