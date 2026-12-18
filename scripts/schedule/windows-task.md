# Windows Task Scheduler (when the runner is a Windows workstation with WSL)

Create the task once, from an elevated PowerShell, adjusting the user and path:

```powershell
schtasks /Create /TN "FDA SCAIL monthly draft" /SC MONTHLY /D 5 /ST 06:00 `
  /TR "wsl.exe -d Ubuntu --cd ~/fda-reporting-agent -- bash -lc 'set -a; [ -f ~/.config/fda-reporting-agent.env ] && . ~/.config/fda-reporting-agent.env; scripts/headless-run.sh previous'"
```

The run drafts and QA-checks the month that just ended and, when
`teams.enabled` is on, posts a draft-ready notice. It never approves or
publishes. Secrets (`FDA_GRAPH_*`, `FDA_TEAMS_WEBHOOK`) live in
`~/.config/fda-reporting-agent.env`, not in the repo.
