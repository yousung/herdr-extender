# herdr-extender

Routines, bots and folders for the [Herdr](https://herdr.dev) desktop app. Your coding agents start on a schedule, work across your projects, and come back to you only when they need you.

[한국어](README.ko.md)

![Herdr with spaces in folders and the Bots and Routines buttons](docs/images/spaces.en.png)

| | What it does |
| --- | --- |
| **[Folders](#folders)** | Group the spaces in the sidebar. |
| **[Bots](#bots)** | An agent above your spaces. It hands work to them and gathers the results. |
| **[Routines](#routines)** | Claude Code or Codex does a job at set times, in a space you choose. |

Each works without the others. The screenshots show sample data.

## What it aims for

- **A space keeps its purpose.** Work that spans several projects doesn't belong in any one of them. A bot has a place of its own above the spaces, and each task it gives out runs in the project it is about.
- **You see the work.** Agents run in ordinary Herdr tabs. You can watch one, answer it or take it over. When a task is done, its result is saved and its tab closes.
- **You are asked only when it matters.** A task that needs a decision waits and shows its question. A check that finds nothing new says nothing.
- **Plain files on your computer.** Routines, instructions and memory are Markdown. You can read and edit them, and so can an agent. There is no server and no account.
- **The agents you already have.** It starts your own `claude` or `codex`, with your login and whatever you have connected to it, such as Notion or Slack.
- **Any language.** All words are in one file per language.

## Install

You need:

- the Herdr desktop app, opened at least once
- Python 3.9 or later
- `claude` or `codex`

It has been tried on macOS only.

```sh
git clone https://github.com/yousung/herdr-extender.git
cd herdr-extender
sh install.sh
```

Herdr switches to a copy of your layout that has the **Bots** and **Routines** buttons at the top right. The command palette also has **Routines · Bots**.

To update, run `git pull` and `sh install.sh` again.

> [!WARNING]
> New routines, new bots and all tasks a bot gives out run with **full access** and never ask. Read [Permissions](#permissions) before you turn one on.

## Folders

1. Click the folder button next to **Spaces** in the sidebar. Give the folder a name and a color.
2. Drag spaces into it, or right-click a space and choose **Move to folder**.
3. Click the folder to fold it. It then shows the most urgent thing going on inside.

Right-click a folder to rename it, change its color, make a space in it or delete it. Deleting a folder leaves its spaces open. Only this computer's spaces can go into folders; those of other machines keep their plain list.

## Bots

![A bot with a task that needs an answer, one in progress and recent results](docs/images/bots.en.png)

### Give out your first task

1. **Set a working folder for each space.** Right-click a space and choose **Set work folder…**, or use **Spaces and working folders** on the Bots screen. No new agent is started in a space without one. All bots share this setting.
2. **Make a bot.** Click **Bots**, then **New bot**. Give it a name and say what it looks after.
3. **Open its chat.** Click **Open chat** and tell it what you want, for example: *“Check the blog and the shop for broken links and tell me what you found.”*

The bot sends the work to the spaces, waits for the results and reports back in its chat. It can send to one space or to every space in a sidebar folder.

### While it works

- Each task runs in a new tab of its space. The tab closes when the result is in. It stays open if you moved it or have something typed there.
- At most three tasks run at once, and one per working folder. The others wait their turn, also while your own agent is working in that folder.
- A task that needs you is listed under **Needs you** with its question. Click **Go and answer**, answer in its tab, and it goes on.
- Click any task to read its result.

### Instructions and memory

Each bot is a folder with two files. You can edit both on the Bots screen.

| File | What is in it |
| --- | --- |
| `SOUL.md` | Who the bot is, how it works and where new data goes: a repository, a document, a channel. |
| `MEMORY.md` | What it should remember. The bot writes here too. |

### Settings

![The settings of a bot](docs/images/bot-settings.en.png)

| Setting | What it does |
| --- | --- |
| **Agent and model**, **Reasoning effort** | What the bot's chat and its own checks run with. |
| **Permission** | **Full access** never asks. **Ask me** asks before changes outside the bot's own folder. Tasks it gives out always run with full access. |
| **Active** | Off: no new chats, tasks or checks of its own. What is already running goes on, and so do routines you made for it; pause those yourself. |
| **Look around** | Every 4, 6, 8 or 12 hours the bot checks for something you should know about. After a check that found nothing, it skips the next ones for up to a day unless a task it sent has changed. Off at first. |
| **Memory upkeep** | Tidies `MEMORY.md` every day at 3:15 and keeps a copy of how it was. Off at first. |
| **Notifications** | Choose what the bot tells you about, or mute it. |

A new agent, model or permission counts from the next chat. **Look around** and **Memory upkeep** use your agent's usage: at most six runs and one run a day.

## Routines

![The list of routines with their next and last runs](docs/images/routines.en.png)

### Make a routine

![Editing a routine](docs/images/routine-edit.en.png)

1. Click **Routines**, then **New routine**.
2. Write what the agent should do, as you would tell it in a chat.
3. Choose the agent, the permission, the target (a space or a bot) and the working folder.
4. Set the schedule: hourly, daily, weekdays, weekly, or a five-field cron expression.
5. Click **Save**. It runs on schedule until you pause it.

Use the switch to pause or resume a routine. The **⋯** menu has **Run now**, **Edit** and **Delete**. **Runs** lists what ran, and a click shows what the run left.

### More options

All but **Session** are under **Advanced**.

| Option | What it does |
| --- | --- |
| **Session** | **Start fresh** each time, or **Continue** in the same window. |
| **Allowed tools** | Claude only: what it may use without asking when the permission is **Ask me**. |
| **Check first** | A shell command. The scheduled run is skipped unless it exits with 0. |
| **Time limit** | After that many minutes the run counts as failed. |
| **Close the window when done** | Turn it off to keep the window open after a run. |

### When it runs

Cron starts the routines, so the Herdr window may be closed. Nothing runs while the computer is off or asleep. A missed run is shown as **Missed** and isn't made up.

## Permissions

New routines, new bots and all work a bot sends have **full access**: the agent starts with `--dangerously-skip-permissions` (Claude) or `--dangerously-bypass-approvals-and-sandbox` (Codex) and never asks. Claude's question about trusting a new folder is answered with yes. An unattended routine would otherwise stop and wait.

It also means that a routine which reads mail or web pages can be led by instructions hidden in them. Choose **Ask me** for those. The routine then waits in its tab until you answer. Tasks a bot gives out have no such choice.

## Files and commands

Everything you make is in `~/.config/herdr-extender`:

| Path | What is in it |
| --- | --- |
| `routines/<id>.md` | One routine |
| `bots/<id>/` | One bot: `SOUL.md`, `MEMORY.md` and its settings |
| `runs/` | The history and results |
| `spaces.json` | The working folder of each space |

The sidebar's folders are in `~/.config/herdr-space-folders.json`, in the format of [herdr-space-folders](https://github.com/jankeesvw/herdr-space-folders).

A routine looks like this. You can edit it by hand, and so can an agent.

```md
---
name: "Morning check"
enabled: false
schedule: "0 9 * * *"
target: "space:sp77cdd"
folder: "~/Projects/blog"
agent: "claude"
permission: "full"
allow: []
args: ""
session: "new"
precheck: ""
timeout_minutes: 60
close_when_done: true
---
Read TODO.md and do what is due today.
```

The `herdr-extender` command does the same from a terminal and prints JSON. It is in `~/.local/bin`.

| Command | What it does |
| --- | --- |
| `list`, `runs` | Show the routines, or the history |
| `run <id>`, `enable <id>`, `disable <id>` | Run, resume or pause a routine |
| `create '<json>'` | Make a routine that stays paused until you turn it on |
| `bots` | Show the bots, spaces and folders |
| `send <space> '<task>'` | Have a new agent do a task in a space |
| `send --folder <folder> '<task>'` | The same in every space of a sidebar folder |
| `wait <run>`, `cancel <run>` | Wait for a task, or call off one that hasn't started |

A bot learns these commands from its `SOUL.md`.

## What the installer changes

| What | Where |
| --- | --- |
| The mod | `~/.config/herdr-app/mods/herdr-extender` |
| A copy of your current layout with the two buttons and this sidebar list | `~/.config/herdr-app/layouts/herdr-extender.json` |
| The command | `~/.local/bin/herdr-extender`, `~/.local/share/herdr-extender` |
| One line in your crontab, run every minute | `crontab -l` |

To take all of it out, keep Herdr open and run:

```sh
sh install.sh --uninstall
```

You get back the layout you had. It refuses while tasks are still running or waiting. Your routines, bots, history and folders stay in `~/.config`.

## Languages

English and Korean. Click the language name at the top of the Routines or Bots screen to change it. Another language is one new file: see [CONTRIBUTING.md](CONTRIBUTING.md).

## License

[Apache License 2.0](LICENSE). Anyone may use, change, share and sell it.

If you pass it on, changed or not, or pass on something you built from it, you have to say where it came from, whether you sell it or give it away: keep [LICENSE](LICENSE) and [NOTICE](NOTICE) with it, and mark the files you changed. A line like this in your README is welcome, too:

> Based on [herdr-extender](https://github.com/yousung/herdr-extender) by yousung (Apache-2.0).

## Credits

- The sidebar list builds on Herdr's own (Apache-2.0) and on [herdr-space-folders](https://github.com/jankeesvw/herdr-space-folders) by Jankees van Woezik (MIT). See [NOTICE](NOTICE).
- The idea of bots and routines comes from [Orca](https://github.com/stablyai/orca). No code was taken from it.
