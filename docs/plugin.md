# Claude Code plugin

English | [Українська](plugin.uk.md)

This repository is also a Claude Code plugin. The plugin is optional: a project created from the template works without it.

## What it brings

| Part | Name | What it does |
|------|------|--------------|
| Agent | `vps-workbench:executor` | Does exactly one plan item. It works by the project's `CLAUDE.md` and `dev/docs/WORKFLOW.md`, so it needs a project from the template |
| Agent | `vps-workbench:texts` | Writes texts for publication; set to the Opus model with high effort |
| Agents | `vps-workbench:cleanup-auditor`, `deps-auditor`, `docs-auditor`, `query-auditor`, `security-auditor` | Look for problems in the stack and its projects and write a report: [Auditors](auditors.md). They work in a clone of this repository; anywhere else they stop and say so |
| Skill | `/vps-workbench:start-project` | Creates a project from the template in your clone, following `NEW_START.md`. Runs only when you type it |
| Hook | `UserPromptSubmit` | Warns before an expensive turn: a context over 300,000 tokens, or a pause of more than 60 minutes with a context over 100,000. Send the message again to let it through |

The agents' instructions and the hook's warning are in Ukrainian.

The hook needs Python 3 and, on Windows, Git Bash. It tries `python3`, `python` and `py` in turn. If none of them works, your
message still goes through and Claude Code shows a hook error. To switch the hook off, set the environment variable
`CONTEXT_GUARD_OFF=1`. If you added `context_guard.py` to your settings by hand, remove that entry, or it runs twice.

## Install

You need Claude Code 2.1.275 or later. In a terminal:

```bash
claude plugin install vps-workbench --marketplace riadovsystems/vps-workbench
```

This installs the plugin for you in all projects. Start a new session afterwards, or run `/reload-plugins` in an open one.

### For one project

Put this into the project's `.claude/settings.json`, next to what is already there:

```json
{
  "extraKnownMarketplaces": {
    "vps-workbench": {
      "source": {
        "source": "github",
        "repo": "riadovsystems/vps-workbench"
      }
    }
  },
  "enabledPlugins": {
    "vps-workbench@vps-workbench": true
  }
}
```

The file switches the plugin on but does not install it. On each machine, run this once in the project's directory:

```bash
claude plugin install vps-workbench --marketplace riadovsystems/vps-workbench --scope project
```

## Update

```bash
claude plugin marketplace update vps-workbench
claude plugin update vps-workbench@vps-workbench
```

Then start a new session or run `/reload-plugins`. Run both commands: right after another update, the second one alone may not
see the new version. If you installed the plugin for one project, run them in its directory.

Claude Code does not update plugins from third-party marketplaces on its own by default. You can turn auto-update on in
`/plugin`, on the **Marketplaces** tab.

## Remove

```bash
claude plugin uninstall vps-workbench@vps-workbench
claude plugin marketplace remove vps-workbench
```

## What the plugin does not bring

| What | Where it comes from |
|------|---------------------|
| Rules: `CLAUDE.md`, `dev/docs/` | The skeleton. [`sync`](getting-started.md#updating-a-project) updates the shared ones in your projects |
| Scripts and checks: `finish_item.py`, `run_tests.py`, `tests/` | The skeleton, the same way |
| Settings in `.claude/settings.json`: environment variables, permissions, model | The skeleton has a file with one variable. It sets no permissions or model: add your own |
| Status line | `dev/tools/claude_setup/statusline.py` in the project; you switch it on in your own settings, as described at the top of the script |

**Keep the agents in the project's `.claude/agents/`.** The skeleton puts them there, and the plugin does not replace them:

- The plugin's agents answer only to their full names. The rules in the skeleton call `executor`, and with the plugin alone
  Claude Code does not find an agent with that name.
- Cloud sessions do not see plugins installed on your computer and do not add marketplaces from a project's settings. The files
  in `.claude/agents/` are part of the repository, so they are there.

## What has been checked

On 2026-12-22, before the repository was on GitHub: a local git copy stood in for the GitHub address, and each configuration
was new and not signed in.

| Check | Windows 11, Claude Code 2.1.295 | Linux container, Claude Code 2.1.355 |
|-------|---------------------------------|--------------------------------------|
| Installation with the command above | OK | OK |
| Installation for one project | OK | not run |
| A new version arrives with the update commands | OK | not run |
| Claude Code finds `executor` and `texts`, the skill and the hook | OK | OK |
| Both of them start by their full names, and the skill gets your request | OK, with a stand-in for the model | not run |
| The hook stops an expensive turn and lets the repeated message through | the script only | OK, in an interactive session with a stand-in for the model |

From GitHub itself, on 2026-12-24, on Windows 11: the command above installs the plugin into a clean configuration.

Not checked: the agents and the skill with a live model, the auditors (added later) in an
installed plugin, auto-update, macOS.

`claude plugin details` in 2.1.295 shows `Agents (0)` for this plugin although both agents load; 2.1.355 shows them.
