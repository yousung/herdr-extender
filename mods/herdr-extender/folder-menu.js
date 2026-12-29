// The right-click menus of a folder and of a space. ↑/↓ move, Enter runs, Esc closes.
// The space's items are those of Herdr's own `menu` mod (Apache-2.0), with its folder here and on disk.
import { div } from "gpui-kit";
import { h_flex, v_flex } from "gpui-base";
import { closeOverlay, exec, openOverlay, panes, run, spaces } from "herdr";
import { openFolderEditor } from "./folder-edit.js";
import { filing, folderOf, folders, foldersBroken, paint, removeFolder, saveFolders } from "./folders.js";
import { t } from "./i18n.js";
import { newSpaceIn, place } from "./spaces.js";
import { icon } from "./ui.js";
import { openWorkFolder } from "./work-folder.js";

// A menu longer than this scrolls.
const MOST = 11;

class Items {
  constructor(options, cx) {
    this.options = options;
    this.at = 0;
    this.focus = cx.focus_handle();
    this.focus.focus();
  }

  close() { closeOverlay(this.options.overlay); }

  // Closes the menu, then does something that needs no answer.
  leave(action) {
    this.close();
    action();
  }

  save(cx, change) {
    if (this.busy) return;
    this.busy = true;
    // A click beside the menu closes it; the change goes on.
    cx.spawn(async () => {
      await saveFolders(change);
      this.close();
    }, { owner: null });
  }

  render(c) {
    const items = this.items(c);
    return v_flex().id("folder-menu").track_focus(this.focus).w_full().min_h(0).p(5).bg(c.popover).text_size(12.8)
      .when(items.length > MOST, (el) => el.h(MOST * 32).overflow_y_scrollbar())
      .on_key_down((e, cx) => {
        if (e.key === "down") this.at = (this.at + 1) % items.length;
        else if (e.key === "up") this.at = (this.at + items.length - 1) % items.length;
        else if (e.key === "enter") items[this.at]?.action(cx);
        else if (e.key === "escape") this.close();
        else return;
        cx.stop_propagation();
        cx.notify();
      })
      .when(Boolean(this.question), (el) => el.child(div().px(9).pt(6).pb(8).flex_none().text_size(12.3).text_color(c.muted).child(this.question)))
      .children(items.map((item, i) => v_flex().flex_none()
        .when(Boolean(item.line), (el) => el.child(div().mx(7).my(4).h(1).bg(c.border)))
        .child(h_flex().id(`item-${item.key}`).h(32).px(9).gap(10).rounded(7).items_center().text_color(item.color ?? c.foreground).cursor_pointer()
          .when(Boolean(item.inside), (el) => el.pl(28))
          .when(Boolean(item.tip), (el) => el.tooltip(item.tip))
          .when(i === this.at, (el) => el.bg(c.selected)).hover((s) => s.bg(c.hover))
          .on_click((_e, cx) => { this.at = i; item.action(cx); cx.notify(); })
          .child(icon(item.icon, 14).text_color(item.tint ?? item.color ?? c.muted))
          .child(div().flex_1().min_w(0).truncate().child(item.label))
          .when(Boolean(item.mark), (el) => el.child(div().flex_none().text_color(c.dim).child(item.mark))))));
  }
}

// `count`: how many spaces are in the folder.
export class FolderMenu extends Items {
  items(c) {
    const { id, count } = this.options;
    if (this.question) {
      return [
        { key: "keep", icon: "x", label: t("edit.cancel"), action: () => this.close() },
        { key: "delete", icon: "trash", label: t("menu.delete"), color: c.ansi1, action: (cx) => this.save(cx, (data) => removeFolder(data, id)) },
      ];
    }
    return [
      { key: "new", icon: "plus", label: t("folders.new_space"), action: () => this.leave(() => newSpaceIn(id)) },
      { key: "edit", icon: "pencil", label: t("folders.edit"), action: () => this.leave(() => openFolderEditor({ id })) },
      {
        key: "ask", icon: "trash", label: t("folders.delete"), color: c.ansi1, line: true,
        action: () => {
          this.question = t("folders.delete_sure", { name: String(folders().list.find((f) => f.id === id)?.name ?? ""), n: count });
          this.at = 0;
        },
      },
    ];
  }
}

// A space's checkout: "main" (a repo's own), "linked" (a worktree), or null.
async function checkout(cwd, on) {
  const top = await exec("git", ["rev-parse", "--path-format=absolute", "--show-toplevel"], { cwd, on });
  const common = await exec("git", ["rev-parse", "--path-format=absolute", "--git-common-dir"], { cwd, on });
  if (top.code !== 0 || common.code !== 0) return null;
  return common.stdout.trim() === `${top.stdout.trim()}/.git` ? "main" : "linked";
}

// `ordinary`: of this computer and not a bot's, so it can be filed and sent work.
export class SpaceMenu extends Items {
  constructor(options, cx) {
    super(options, cx);
    const space = spaces().find((s) => s.id === options.id), cwd = space && place(space, panes());
    if (!cwd) return;
    cx.spawn(async (cx) => {
      this.git = await checkout(cwd, space.machine).catch(() => null);
      cx.notify();
    });
  }

  folderItems(c) {
    const { id: space } = this.options, folder = folderOf(folders(), space);
    const item = (id, label, tint) => ({
      key: `folder-${id}`, icon: "folder", label, tint, inside: true, mark: id === folder ? "✓" : "",
      action: (cx) => (id === folder ? this.close() : this.save(cx, filing(space, id))),
    });
    return [
      ...folders().list.map((f) => item(f.id, String(f.name ?? ""), paint(c, f.color))),
      { key: "folder-new", icon: "folder-plus", label: t("folders.new"), inside: true, action: () => this.leave(() => openFolderEditor({ space })) },
      ...(folder ? [item(null, t("folders.none"), c.dim)] : []),
    ];
  }

  items(c) {
    const { id, ordinary } = this.options;
    const worktree = (action, label) => ({
      key: action, icon: "branch", label,
      action: () => this.leave(() => openOverlay({ mod: "worktree", kind: "dialog", ...(action === "open" ? { width: 560, height: 480 } : { width: 440, height: 260 }), props: { space: id, action } })),
    });
    return [
      { key: "rename", icon: "pencil", label: t("spaces.rename"), action: () => this.leave(() => run("space.rename", { id })) },
      ...(ordinary && !foldersBroken() ? [{ key: "move", icon: "folder", label: t("spaces.move"), tip: t("spaces.move_hint"), mark: this.open ? "▾" : "▸", action: () => { this.open = !this.open; } }] : []),
      ...(this.open ? this.folderItems(c) : []),
      ...(ordinary ? [{ key: "work", icon: "terminal", label: t("spaces.work_folder"), action: () => this.leave(() => openWorkFolder(id)) }] : []),
      ...(this.git ? [worktree("new", t("spaces.worktree_new")), worktree("open", t("spaces.worktree_open"))] : []),
      ...(this.git === "linked" ? [worktree("remove", t("spaces.worktree_remove"))] : []),
      { key: "close", icon: "x", label: t("spaces.close"), line: true, action: () => this.leave(() => run("space.close", { id })) },
    ];
  }
}
