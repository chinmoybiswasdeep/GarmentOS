# Control Tower

The Control Tower pages read from the three applications as the signed-in person. They own nothing but what
people say about alerts.

- **Overview**: key figures of TextileFlow, FactoryTrack and VisionQC, each with its definition, data mode and
  read time. A figure that could not be read says Unavailable or Not permitted; it is never shown as zero.
- **Alerts**: set-aside events, floor alerts, ledger rejections, overdue orders and quality backlogs, most
  severe first. Acknowledge or resolve each with a note. Nobody is notified: open the page.
- **Timeline** (`/timeline?order=…` or `?batch=…`, also linked from order and batch pages): what happened to an
  order or batch in each application, oldest first, with links.
- **Approvals**: TextileFlow approvals waiting for you, and what waits in the other applications (inspections
  for a person, batches on hold) with links; those are decided in their own pages.
- **Health**: each service's readiness, delivery backlog, readers and stations; anything not checked is shown
  as unknown.
- **Event delivery**: each application's outbox: backlog, failures, set-aside events. An administrator can
  replay a set-aside event with a reason; a consumer that already applied it ignores it.
- **Reconciliation**: compares the three applications' records (movements against the ledger, rejections
  against holds, copies of batches, inspections and orders, reservations against free stock). Each difference
  says what to do and where. It changes nothing.
- **Audit trail**: who did what, when, with the reason; exportable.

When something breaks, follow the [runbook](../operations/RUNBOOK.md).
