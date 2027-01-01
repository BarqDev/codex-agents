# codex-agents

Run OpenAI Codex as Claude Code subagents. Claude hands off searches, tests and routine edits to Codex, and that work comes out of your ChatGPT plan's Codex allowance instead of Claude's rate limits.

> Have Codex agents add tests for the parser and check the API docs for stale examples.

Claude starts two Codex agents in parallel. They work like Claude's own subagents. They show up in the same subagent view, stream their steps as they work, and hand back a report.

## Features

- **A `codex` subagent type.** Claude starts it with its normal Agent tool. Every turn is answered by Codex, not by a Claude model.
- **Picks the model for you.** Each tier (Sol, Terra, Luna, and Astra when you ask for it) uses the newest Codex model in its family, so new models are used as soon as they come out.
- **Built-in guidance.** Claude's system prompt gets a short section on when to delegate, which tier to pick and how to write the task. You don't need to edit `CLAUDE.md`.
- **A live panel** in the Claude desktop app. It lists every Codex run with its status, elapsed time and steps, and has a Stop button for each running agent.
- **Your Chrome, when needed.** With `-B`, a task runs in the ChatGPT app's Codex, which can use your own logged-in Chrome.

## Requirements

- macOS or Linux, with `python3`.
- Codex, logged in with your ChatGPT account. The ChatGPT desktop app comes with an up-to-date Codex CLI, and the plugin finds it on its own. A Codex CLI 0.100 or newer on your `PATH` also works, or you can point `CODEX_BIN` at one.
- Open Codex once (the app, or any `codex` command) so it saves its list of models.

## Install

The repository is private. You need read access to it on GitHub, plus a git login for github.com on your machine: an SSH key, or `gh auth login` followed by `gh auth setup-git`.

In a Claude Code terminal session:

```
/plugin install codex-agents --marketplace BarqDev/codex-agents
```

Answer `y` to add the marketplace, then choose the user scope.

<details>
<summary>From a shell, or in the desktop app</summary>

From a shell:

```bash
claude plugin install codex-agents --marketplace BarqDev/codex-agents
```

In the Claude desktop app, where `/plugin` doesn't run: click **+** next to the prompt box, then **Plugins**, **Add marketplace**, enter `BarqDev/codex-agents`, and click **Add plugin**.

</details>

Then start a new session and run:

```
/codex-setup
```

It checks the Codex CLI, your login and the list of models. When everything is ready, it ends with `Ready: Codex subagents will work.` Otherwise it tells you what to fix.

### Turn it on for a whole repo

Commit this to the repo's `.claude/settings.json`. Anyone who opens the repo in Claude Code is then offered the plugin:

```json
{
  "extraKnownMarketplaces": {
    "barqdev-codex-agents": { "source": { "source": "github", "repo": "BarqDev/codex-agents" } }
  },
  "enabledPlugins": { "codex-agents@barqdev-codex-agents": true }
}
```

## Usage

Ask Claude to delegate:

> Have Codex agents review `src/billing` and write tests for `parseInvoice`, in parallel.

Or let Claude decide: its built-in guidance tells it to prefer Codex for work that can be handed off. Claude still does the planning, design decisions and final checks.

### Choosing a model

The `model` in Claude's Agent call picks the Codex tier:

| Agent `model` | Codex tier | Good for |
| --- | --- | --- |
| *(omitted)* | **Sol** | Hard debugging, tricky changes, reviews |
| `sonnet` | **Terra** | Routine work |
| `haiku` | **Luna** | Quick lookups |
| `opus` | **Astra** | The hardest problems, only when you ask for it |

Astra is Codex's frontier tier: the most capable, and the fastest way to use up your weekly allowance. Claude uses it only when you ask, for example "use a Codex Astra agent to review this design." Sol stays the default.

### Options

A task can start with an optional `codex:` line of flags:

```
codex: -t terra -w -e high
Add a --json flag to the export command and update its tests.
```

| Flag | Effect |
| --- | --- |
| *(none)* | Read-only. Codex can look at files but not change them. |
| `-w` | Can edit files in the working directory. No network, not even localhost. |
| `-N` | `-w` plus network, for test suites that need a local database or service. Codex can't limit this to localhost, so it's full network access. |
| `-x` | Full access with network: no sandbox. For browser QA and deploy checks. |
| `-B` | Runs the task in the ChatGPT app's Codex, which can use your Chrome. See [Using your Chrome](#using-your-chrome). |
| `-U` | Loads your own Codex config (`~/.codex/config.toml`), including its document skills for Word, Excel, PowerPoint and PDF files. Use it with `-w` so the files can be saved. |
| `-t sol\|terra\|luna\|astra` | Picks the tier directly. |
| `-e low\|medium\|high\|xhigh\|max` | Reasoning effort. Default: `medium`. |
| `-C <dir>` | Working directory. Default: the session's. |

Apps connected to your ChatGPT account (Figma, Google Drive, Slack and so on) work in every Codex agent, with or without these flags.

### Following up

Send a message to a Codex agent (Claude's SendMessage) and it acts on it:

- **While it's running:** the message is held and handled, in order, as soon as the current run ends.
- **After it has finished:** a new Codex run starts. It gets every message sent since its last answer, plus the earlier task and answer for context.

### Watching and stopping

- **Subagent view:** each agent streams its steps much like the Codex CLI shows them: "Read `src/app.ts`", "Searched for `parseInvoice` in src", "Ran `npm test`", plus its messages and short reasoning notes.
- **Codex agents panel:** opens when an agent starts, or with `/codex-agents`. Click a row to see its steps. Click **■ Stop** to end a running agent, along with the commands it started.
- **Status line:** shows how many Codex agents are running and what the longest-running one is doing.

If a run's process dies without a result (after a force-kill or a reboot, say), it's marked as stopped instead of looking like it's running forever.

When an agent could change files (`-w`, `-N`, `-x`), its report ends with the repo's `git status --short`. That way files changed along the way, such as lockfiles and generated files, show up even if the report doesn't mention them.

### Using your Chrome

Only the ChatGPT app lets its Codex use your Chrome (through the "ChatGPT for Chrome" extension). So `-B` hands the task to the app, and the app's Codex does the browsing with your own logins.

**One-time setup:** in the ChatGPT app, start a Codex thread, send it any message, and rename it **Claude bridge**. Each extra thread named **Claude bridge 2**, **Claude bridge 3** and so on lets one more browser task run at the same time. When every thread is busy, extra tasks wait for one to free up.

Good to know:

- The ChatGPT app must be open. The app's own model and settings are used, so the other flags have no effect.
- Each task tells Codex to ignore earlier tasks in its thread. When a thread gets long, replace it with a new one of the same name.
- Stopping a `-B` task stops it on the Claude side only. The app may still finish it in its thread.
- To test your own app without your logins, use `-x` instead. Codex then uses Playwright in a separate headless browser.

## Usage limits

What limits you is your **weekly Codex allowance**. Claude checks it before starting more than 4 agents at once, and stops handing work to Codex when it reaches 98%. By default it runs up to 6 Codex agents at a time.

To check the allowance yourself:

```bash
codex-agent limits
```

If the last reading is more than an hour old, this makes a tiny probe call (about 10 seconds) to get a fresh one.

## Command line

The plugin's `scripts/codex-agent` runs Codex directly, without Claude. It's installed under `~/.claude/plugins/cache/barqdev-codex-agents/codex-agents/<version>/scripts/`; link it into your `PATH` to use the commands below as written.

| Command | What it does |
| --- | --- |
| `codex-agent run [flags] "task"` | Runs one task and prints the answer. Takes the same flags as above, plus `-v` to print progress live. |
| `codex-agent watch [NAME]` | Shows every running agent live, in a terminal. |
| `codex-agent ps` | Lists recent runs with their state and latest step. |
| `codex-agent stop NAME\|all` | Stops running agents. |
| `codex-agent limits` | Shows your weekly Codex usage. |
| `codex-agent models` | Lists the available Codex models. |
| `codex-agent doctor` | The same check as `/codex-setup`. |

Run logs are kept in `~/.claude/cache/codex-runs/` for 7 days. You can override the defaults with the environment variables `CODEX_BIN`, `CODEX_AGENT_MODEL`, `CODEX_AGENT_TIER` and `CODEX_AGENT_EFFORT`.

## Known limitations

- **Model label:** the subagent view labels Codex agents as Haiku. Nothing is actually sent to Haiku; the first line of each agent's output names the real Codex model.
- **No tool-call rows:** Codex's commands show as lines of text in the agent's view, not as separate tool-call rows.
- **Follow-ups start fresh:** a follow-up gets the earlier task and answer as text, not Codex's working state from that run.

## Troubleshooting

| Problem | Fix |
| --- | --- |
| Codex agents don't start | Run `/codex-setup` and follow what it says. |
| `-B` says no bridge thread was found | Create a Codex thread named **Claude bridge** in the ChatGPT app and send it one message. |
| `-B` tasks are never picked up | Open the ChatGPT app. Tasks wait until it's running. |
| An agent can't reach `localhost` | Use `-N` instead of `-w`. |
| The install asks for a GitHub login, or fails | Check that you have access to `BarqDev/codex-agents` and that `git ls-remote https://github.com/BarqDev/codex-agents` works. |

## Changelog

- **0.6.1** (2027-01-01): Claude now knows about the `xhigh` and `max` effort levels, and uses them only for the hardest tasks or when you ask. The Chrome bridge skips archived "Claude bridge" threads.
- **0.6.0** (2026-12-19): Astra, Codex's frontier tier, is available when you ask for it, with `-t astra` or the Agent model `opus`. It uses the newest Astra model (now GPT-6.3 Astra). Sol stays the default.
- **0.5.2** (2026-12-03): A Stop button for each running agent in the panel, and `codex-agent stop`. Runs whose process died are marked stopped instead of running forever.
- **0.5.1** (2026-12-03): Steps read like the Codex CLI: commands show as what they do (Read, Searched, Listed, Ran), messages keep their formatting, Codex's short reasoning summaries appear, and successful reads no longer print raw output.
- **0.5.0** (2026-11-25): `-B` runs browser tasks in the ChatGPT app's Codex, which can use your own Chrome, through "Claude bridge" threads you create in the app.
- **0.4.3** (2026-11-25): `-U` loads your own Codex config, adding its document skills for Word, Excel, PowerPoint and PDF files.
- **0.4.2** (2026-11-24): Messages sent to a Codex agent while it runs are carried out, in order, once its current run finishes.
- **0.4.1** (2026-11-22): Claude now stops handing work to Codex at 98% of the weekly Codex allowance, up from 85%.
- **0.4.0** (2026-11-22): Follow-ups to finished agents start a new run; reports always reach Claude; `-N` adds network to `-w`; `limits` makes a probe call when its reading is stale; reports end with `git status`; the status line shows running agents.
- **0.3.0** (2026-11-21): First shared release: the `codex` subagent type, the Codex agents panel, built-in guidance and `/codex-setup`.
