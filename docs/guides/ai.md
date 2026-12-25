# AI features

AI answers need `TEXTILEFLOW_MODE=FULL_AI` and the local model server (`make llm`, macOS on Apple silicon). In
any other mode the pages say AI is off; nothing is invented in its place. The model runs on the same machine:
no document leaves it unless an administrator points TextileFlow at another server and explicitly allows it.

- **Ask the records**: questions about orders, materials, quarantine, suppliers and invoices. The model chooses
  among read-only tools; the answer cites what the tools returned and is withheld if a number in it is not in
  those results. It changes nothing: a request to approve or change is declined. A role without the right to
  a figure does not get it.
- **Handbook**: answers from the factory handbook with the sections they come from. Sections you may not read
  are never searched for you. Unanswerable questions are refused; instructions planted in a document are
  screened at indexing.
- **Dispute drafts** (Invoice matching): a draft letter for a discrepancy, checked so that every number comes
  from the records or the policy. A person approves it; nothing is sent.
- **AI runs**: every model call with its model, tools, time, tokens and outcome.
- **Document fields** are read by rules, not by the model. An evaluation of the local model on new layouts is in
  [extraction_unseen.md](../../evaluations/textileflow/extraction_unseen.md); it is not in the application.

Limits: the model can reason wrongly while citing correct numbers; read the answer, not only its sources.
