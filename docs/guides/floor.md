# Floor, batches and transport (FactoryTrack)

## Batches and movements

- **Floor and movements** shows the floor map, each station with its batches, alerts and readers. Every batch
  has a page with its history and what TextileFlow answered for each movement.
- Readers report scans (over MQTT or HTTP). A repeated scan is kept as a repeat and moves nothing; a scan dated
  before the batch's last move raises an alert; a scan of a label that no longer exists is kept as GONE.
- A batch can be moved by hand (audited), split into new labels, merged with like batches, used at a production
  station, scrapped in rework or shipped. Quantities are conserved; the genealogy check verifies it.

## Holds

A quality rejection holds the batch automatically. A person with quality rights can also hold a batch for a
rejection the floor missed, and releases a hold with a reason. Releasing on the floor does not release stock
from TextileFlow's quarantine: that is decided there.

## Transport tasks

**Transport tasks** lists requests from QUEUED through ASSIGNED, PICKUP, IN_TRANSIT and DELIVERED to COMPLETED,
or cancelled with a reason before loading. Each step must be the next one, on the current version; a repeated
or skipped step is refused. Dispatch is by a person or to the nearest idle vehicle. **The vehicles are virtual:
GarmentOS drives nothing.** A batch moves when a reader at the destination scans it, not when a task completes.

## Transport simulation

**Transport simulation** compares people with trolleys and three vehicle dispatch rules on the same demand,
seed by seed, on a made-up floor. Build a scenario, run it, compare, and replay one seed. The results describe
the assumptions, not a real floor ([evaluation](../../evaluations/factorytrack/dispatch.md)).
