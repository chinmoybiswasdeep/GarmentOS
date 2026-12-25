"""Event delivery between GarmentOS applications: each producer's relay sends its own outbox over HTTP to
the applications that subscribe; each consumer records every event id in its own inbox and applies an event
once. Nothing here reads or writes another application's database."""
