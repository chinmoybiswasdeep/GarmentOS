# Fabric inspection (VisionQC)

## Inspect

1. **Fabric inspection**: submit an image for a station, with the batch it belongs to. Images also arrive from
   a replay client or camera station; each reports a heartbeat, and stations show Online, Offline or Never seen.
2. The image is checked first (too dark, too bright, out of focus). An unusable image gets no score and is marked
   UNUSABLE with the reason; it waits for someone to decide on a new capture.
3. The model scores it and draws a heat map of where it looks unusual. The page shows the score, the
   thresholds, the model version and the time it took. **The score is not a probability and not a defect
   class.**
4. A clearly normal image is accepted. Anything else waits for a person.

## Review

- A quality inspector accepts, rejects or asks to inspect again. **Whoever submitted the image cannot reject
  it alone.** A second decision on the same inspection is refused.
- A rejection is sent to FactoryTrack, which holds the batch, and to TextileFlow, which moves the stock to
  quarantine and names the orders it affects.
- "Inspect again" decides nothing: it sends no event and leaves any hold. A new image of the item can then be
  submitted as a reinspection; an accepted reinspection does not release a hold. A person with quality rights
  releases the hold in FactoryTrack, with a reason.

## Model versions

An administrator can switch the model version in use, with a reason, after it loads. Earlier inspections keep
the version that scored them.

## Limits

The model has seen only generated fabric. Noise and uneven light push good images towards rejection, and a new
fabric type needs its own good images and thresholds. See the [evaluation](../../evaluations/visionqc/vision.md).
