#!/bin/sh
# Installs or updates herdr-extender; sh install.sh --uninstall takes it out again.
# Routines, bots and their history in ~/.config/herdr-extender are never touched.
set -eu

here=$(cd "$(dirname "$0")" && pwd)
app_home=${HERDR_APP_HOME:-${XDG_CONFIG_HOME:-$HOME/.config}/herdr-app}
share="$HOME/.local/share/herdr-extender"
command="$HOME/.local/bin/herdr-extender"
mod="$app_home/mods/herdr-extender"
layout="$app_home/layouts/herdr-extender.json"

python=$(command -v python3) || { echo "python3 is needed." >&2; exit 1; }
[ -d "$app_home" ] || { echo "Open the Herdr app once first: $app_home is missing." >&2; exit 1; }

ours() { HERDR_EXTENDER_COMMAND="$command" "$python" -B "$here/bin/herdr-extender" "$@"; }

# Quiet when it works; the reason when it doesn't.
cron() { said=$(ours cron "$@" 2>&1) || { echo "Couldn't change the crontab: $said" >&2; return 1; }; }

# True or False: is this command's own line in the crontab, and not turned off?
ticking() { cron status && printf '%s' "$said" | "$python" -c 'import json, sys; print(json.load(sys.stdin)["on"])'; }

# Everything is moved aside or made in folders of this run's own, beside the place it belongs.
# What was there comes back when a later step fails.
share_stage="" command_stage="" mod_stage="" begun="" held="" uninstalling=""

stage() { mkdir -p "$1" && mktemp -d "$1/.herdr-extender.XXXXXX"; }
there() { [ -e "$1" ] || [ -L "$1" ]; }

swap() { # name, current, stage: without a stage/new the current one only goes
  begun="$begun $1"
  if there "$3/new"; then : > "$3/placing"; fi
  # The command is replaced in one step: cron may call it at any moment, and it may not be missing then.
  if [ "$1" = command ] && there "$3/new" && there "$2"; then
    # Two lines: with && a failed copy wouldn't stop this.
    cp -pP "$2" "$3/copy"
    mv "$3/copy" "$3/old"
  elif there "$2"; then mv "$2" "$3/old"; fi
  if there "$3/new"; then mv -f "$3/new" "$2"; fi
}
restore() { # name, current, stage
  case $begun in *$1*) ;; *) return 0 ;; esac
  # Only what this run has put there is deleted.
  if there "$3/placing" && ! there "$3/new" && { [ "$1" != command ] || ! there "$3/old"; }; then rm -rf "$2" || return 1; fi
  if there "$3/old"; then mv -f "$3/old" "$2" || return 1; fi
}
undo() {
  failed=""
  restore mod "$mod" "$mod_stage" || failed=1
  restore command "$command" "$command_stage" || failed=1
  restore share "$share" "$share_stage" || failed=1
  if [ -n "$uninstalling" ] && there "$mod_stage/layout" && ! there "$layout"; then
    mv "$mod_stage/layout" "$layout" && echo "Pick the herdr-extender layout again if Herdr shows another one now." >&2 || failed=1
  fi
  if [ -n "$ticked" ]; then
    now=$(ticking) || now=$ticked
    case $ticked$now in
      FalseTrue) cron remove || failed=1 ;;
      TrueFalse) cron install || failed=1 ;;
    esac
  fi
  [ -z "$failed" ]
}
ticked=""
finish() {
  status=$?
  trap - EXIT
  trap '' HUP INT TERM
  set +e
  if [ "$status" != 0 ]; then
    if undo; then
      echo "Nothing was changed; what was there before is still there." >&2
    else
      echo "Not everything could be put back. What was there is in: $share_stage $command_stage $mod_stage" >&2
      share_stage="" command_stage="" mod_stage=""
    fi
  fi
  if [ -z "$held" ]; then :
  # A command from before the removal may still be running. After a new install it has to know.
  elif [ "$status" = 0 ]; then ours unfinished --release --removed > /dev/null ||
    # What holds everything back stays then; it ends by itself.
    echo "Couldn't note the removal. Wait 10 minutes before you install it again." >&2
  else ours unfinished --release > /dev/null; fi
  for made in "$share_stage" "$command_stage" "$mod_stage"; do
    [ -z "$made" ] || rm -rf "$made"
  done
  exit "$status"
}
trap finish EXIT
trap 'exit 1' HUP INT TERM

if [ "${1:-}" = --uninstall ]; then
  uninstalling=1
  # From here on nothing new is accepted or started, until finish.
  held=1
  left=$(ours unfinished --hold) || { echo "Couldn't look for running tasks: $left" >&2; exit 1; }
  printf '%s' "$left" | "$python" -c '
import json, sys
left = json.load(sys.stdin)
if left["runs"]:
    print("Still running or waiting: %d. Let them finish, answer them or close their windows, then uninstall again." % left["runs"], file=sys.stderr)
for path in left["broken"]:
    print("Nobody can tell whether this run is over: %s. Close its window, delete it, then uninstall again." % path, file=sys.stderr)
sys.exit(bool(left["runs"] or left["broken"]))'
  ticked=$(ticking)
  cron remove
  share_stage=$(stage "$HOME/.local/share")
  command_stage=$(stage "$HOME/.local/bin")
  mod_stage=$(stage "$app_home/mods")
  if there "$layout"; then cp -p "$layout" "$mod_stage/layout"; fi
  # It changes nothing when it refuses.
  "$python" -I "$here/scripts/layout.py" remove "$app_home"
  swap mod "$mod" "$mod_stage"
  swap command "$command" "$command_stage"
  swap share "$share" "$share_stage"
  echo "Removed. Your routines and bots are still in ~/.config/herdr-extender."
  exit 0
fi

ticked=$(ticking)
share_stage=$(stage "$HOME/.local/share")
command_stage=$(stage "$HOME/.local/bin")
mod_stage=$(stage "$app_home/mods")
mkdir "$share_stage/new"
cp -R "$here/lib" "$here/bin" "$share_stage/new/"
find "$share_stage/new" -name __pycache__ -type d -prune -exec rm -rf {} +
# cron's PATH may not reach this python, so the command names it.
printf '#!/bin/sh\nHERDR_EXTENDER_COMMAND="%s" exec "%s" "%s" "$@"\n' "$command" "$python" "$share/bin/herdr-extender" > "$command_stage/new"
chmod +x "$command_stage/new"
cp -R "$here/mods/herdr-extender" "$mod_stage/new"
cp "$here/LICENSE" "$here/NOTICE" "$mod_stage/new/"

swap share "$share" "$share_stage"
swap command "$command" "$command_stage"
swap mod "$mod" "$mod_stage"
# A line the person has commented out stays off.
cron install --keep-off
"$python" -I "$here/scripts/layout.py" add "$app_home"
echo "Installed. In Herdr: command palette > Routines, or the buttons in the herdr-extender layout."
