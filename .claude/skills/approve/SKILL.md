---
name: approve
description: Lock a team section or the final report with the approving lead's name. Only the lead runs this.
argument-hint: YYYY-MM <report | team slug>
disable-model-invocation: true
---

Arguments: $ARGUMENTS (the month, then `report` or a team slug).

1. Ask for the approver's full name if this session does not have it.
2. Run `python -m fda_status approve <month> <target> --by "<name>"`.
3. Show the recorded hash and say that any later edit means approving again.
   For `report`, say that `/publish <month>` posts it.
