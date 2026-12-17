---
name: publish
description: Post the approved monthly report to the SharePoint publish folder and save the month's fact ledger to history. Only the approving lead runs this.
argument-hint: YYYY-MM
disable-model-invocation: true
---

1. Ask for the publisher's full name if this session does not have it.
2. Confirm with the lead: "Post out/$ARGUMENTS/FDA_Monthly_Status_$ARGUMENTS.docx
   to the SharePoint publish folder?" Continue only on a clear yes.
3. Run `python -m fda_status publish $ARGUMENTS --by "<name>"`.
   If it is refused, show the reason and stop. Do not work around it.
4. Show where the report and the ledger were written.
