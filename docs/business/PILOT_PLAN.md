# Pilot plan

A pilot of GarmentOS in one factory, limited in scope, with a manual fallback throughout. Nothing here has
been carried out; it is the plan for a first site. Durations are estimates to agree with the factory.

## Scope

One product family, one store, one cutting section, two sewing lines, the fabric inspection table, and the
supplier invoices for the pilot materials. Everything else continues as today.

## Phases

| Phase | Weeks | What happens | Exit condition |
|---|---|---|---|
| 1. Site survey | 1 | Floor walk, interviews ([DISCOVERY.md](DISCOVERY.md)), network and power check, copies of one week's records | As-is map corrected and signed by the factory |
| 2. Baseline | 2–4 | Measure today's figures on paper: order entry time, stock count difference, inspection rate and misses, invoice disputes, search time for batches | Baseline figures agreed; these become the ROI inputs marked `measured` |
| 3. Security and network review | 2–3 | Who may see what, accounts per person, where the server sits, backups, what leaves the building (nothing by default) | Settings for `FACTORY_PILOT` mode filled in; the service refuses to start otherwise |
| 4. Data preparation | 3–5 | Clean material, style, colour and size codes; load suppliers, buyers, open orders, opening stock | Opening stock reconciled with a physical count |
| 5. Shadow mode | 5–8 | The system runs beside the paper process: documents uploaded, inspection images scored, invoices matched; decisions still made the old way | Differences between system and paper reviewed weekly; thresholds tuned on the factory's own images |
| 6. Limited live use | 9–14 | The paper process stops for the pilot scope only; a person approves every consequential step | Acceptance tests below pass two weeks in a row |
| 7. Review | 15 | Compare with the baseline; decide stop, change or extend | Written go or no-go by the owner |

## Acceptance tests

The criteria in [DISCOVERY.md](DISCOVERY.md#requirements-and-acceptance-criteria-for-a-pilot), measured by
the factory's people, plus:

- Every role signs in with its own account; nobody shares a password.
- A backup is restored into a separate database and compared (`make restore-check`) at least monthly.
- The runbook's recovery checks ([RUNBOOK.md](../operations/RUNBOOK.md)) are walked through once with the
  person who will run the system.

## Training

One session per role, on the factory's own records, in the language people work in: merchandising (orders,
documents), store (receipts, issues, quarantine), quality (inspection review), production (plans, floor),
accounts (invoice matching), managers (overview, alerts, approvals). A one-page guide per role from
[the user guides](../guides/README.md).

## Fallback

The paper forms stay printed and in place during the whole pilot. If the system is unavailable for more than
an hour, the floor returns to paper, and the records are entered afterwards. A rejected roll stays physically
tagged even when the system holds it.

## Safety

GarmentOS controls no machine and no vehicle. Before any camera mount, reader installation or vehicle trial,
a qualified person assesses the site. Vehicles are out of scope for this pilot.

## Monitoring during the pilot

Daily: **Health**, **Alerts**, **Event delivery**. Weekly: **Reconciliation**, a stock spot count, a sample of
accepted rolls re-inspected by hand. Monthly: restore check, review of access rights.

## Scaling after the pilot

Add one area at a time (another line, another store), each with its own baseline and shadow period. Move to
several worker processes and a shared sign-in throttle before more than a handful of people use it at once
(see [KNOWN_LIMITATIONS](../KNOWN_LIMITATIONS.md)).
