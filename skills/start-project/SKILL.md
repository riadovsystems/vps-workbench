---
name: start-project
description: Create a new project (site, web app, API or bot) from the template in a clone of vps-workbench.
argument-hint: "[what you want, for whom, a reference URL if there is one]"
disable-model-invocation: true
---

Create a new project from the template. The request:

$ARGUMENTS

1. Find the stack: the user's clone of vps-workbench. Its root contains `dev/PROJECT_TEMPLATE/NEW_START.md`. Look in the
   current directory and its parents. If it is not there, ask where the clone is, or offer to clone
   `https://github.com/riadovsystems/vps-workbench` into a directory the user names. Do not clone without a "yes".
2. Never create a project inside the plugin's own directory, `${CLAUDE_PLUGIN_ROOT}`: an update replaces it.
3. If the request above is empty, ask what the user wants to build.
4. Read `dev/PROJECT_TEMPLATE/NEW_START.md` in the stack and follow it from phase 0 with this request. It is in Ukrainian
   and is the only source of the steps, the questions and the limits: do not replace them with your own. Paths in it are
   relative to the root of the stack.
5. Talk to the user in the language of the request. Keep the files of the project in the language of the template.
