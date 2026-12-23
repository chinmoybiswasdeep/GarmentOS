# FactoryTrack dispatch comparison (simulation)

Run 2026-12-23T05:25:21+00:00 on macOS-26.6-arm64-arm-64bit, arm. Engine `transport-sim-1`, layout `knit-floor` v1, seeds 1 to 20. 360 simulated shifts in 0.7 s.

**This is a simulation of a made-up floor.** The layout, demand, vehicle speed, handling times and battery figures are assumptions written for the demo, not measurements. The results compare two dispatch rules under those assumptions; they do not predict what a real fleet would do, and no vehicle is controlled by this software.

## Policies

- **FIFO**: First come, first served: the oldest request goes to the vehicle idle longest
- **NEAREST**: Nearest pair: the idle vehicle and waiting request closest to each other are matched first

## Base scenario

3 vehicles; 36 transport requests per hour on average (Poisson arrivals on 11 weighted lanes); an 8-hour shift with the first 30 minutes discarded; 1 m/s along the shortest aisle path; 30 to 60 s to pick up and the same to drop off; 4000 m per charge, charging below 25%, 30 minutes from empty to full.

Mean across seeds, with the 95% interval in brackets.

| Measure | FIFO | NEAREST | NEAREST minus FIFO (paired) |
|---|---|---|---|
| Requests completed per hour | 35.9 (34.9 to 36.8) | 36.0 (35.0 to 37.0) | 0.1 (0.0 to 0.2) |
| Mean wait for a vehicle (min) | 3.22 (2.58 to 3.86) | 2.00 (1.73 to 2.27) | -1.22 (-1.81 to -0.63) |
| 95th percentile wait (min) | 11.40 (9.29 to 13.51) | 7.56 (5.58 to 9.54) | -3.84 (-6.47 to -1.22) |
| Longest wait (min) | 15.2 (13.2 to 17.3) | 21.5 (16.8 to 26.1) | 6.2 (0.9 to 11.5) |
| Mean time from request to delivery (min) | 5.19 (4.54 to 5.83) | 3.97 (3.70 to 4.24) | -1.22 (-1.81 to -0.63) |
| Share of driving done empty (%) | 67.7 (67.3 to 68.1) | 62.3 (61.8 to 62.9) | -5.4 (-6.0 to -4.7) |
| Vehicle time on jobs (%) | 57.8 (56.1 to 59.5) | 54.1 (52.5 to 55.8) | -3.7 (-4.2 to -3.1) |
| Vehicle time charging (%) | 12.1 (11.4 to 12.9) | 10.6 (10.3 to 10.8) | -1.6 (-2.3 to -0.9) |
| Mean requests waiting | 1.40 (0.97 to 1.84) | 0.76 (0.58 to 0.93) | -0.65 (-1.02 to -0.27) |
| Requests still waiting at the end | 1.1 (0.0 to 2.2) | 0.2 (-0.1 to 0.5) | -0.9 (-1.7 to -0.1) |

Both rules complete close to the 36 requests per hour that arrive, so the fleet keeps up and the rules differ in waiting and empty driving rather than in output. NEAREST shortens the mean wait but lengthens the longest wait (paired intervals above). The likely cause, not measured separately: under NEAREST a request far from where vehicles finish their jobs can be passed over again and again, and nothing in the rule prevents it. A real dispatcher would need an age limit or priority.

Intervals are symmetric t intervals; a lower bound below zero for a count only means zero cannot be ruled out.

## Fleet size (36 requests per hour)

| Vehicles | Policy | Completed per hour | Mean wait (min) | Longest wait (min) | Time on jobs (%) | Waiting at end |
|---|---|---|---|---|---|---|
| 2 | FIFO | 32.5 (31.8 to 33.2) | 26.96 (21.43 to 32.49) | 55.9 (47.8 to 63.9) | 78.7 (77.2 to 80.3) | 27.9 (20.6 to 35.1) |
| 2 | NEAREST | 35.1 (34.1 to 36.1) | 8.49 (7.20 to 9.78) | 74.8 (62.7 to 86.8) | 75.4 (73.7 to 77.0) | 7.4 (4.9 to 9.9) |
| 3 | FIFO | 35.9 (34.9 to 36.8) | 3.22 (2.58 to 3.86) | 15.2 (13.2 to 17.3) | 57.8 (56.1 to 59.5) | 1.1 (0.0 to 2.2) |
| 3 | NEAREST | 36.0 (35.0 to 37.0) | 2.00 (1.73 to 2.27) | 21.5 (16.8 to 26.1) | 54.1 (52.5 to 55.8) | 0.2 (-0.1 to 0.5) |
| 4 | FIFO | 36.0 (35.0 to 36.9) | 1.35 (1.22 to 1.48) | 7.4 (5.9 to 9.0) | 43.6 (42.3 to 44.9) | 0.0 (0.0 to 0.0) |
| 4 | NEAREST | 35.9 (34.9 to 36.9) | 0.90 (0.82 to 0.98) | 7.4 (5.3 to 9.5) | 39.7 (38.4 to 40.9) | 0.4 (-0.2 to 1.0) |
| 5 | FIFO | 36.0 (35.0 to 37.0) | 1.02 (0.98 to 1.06) | 3.9 (3.2 to 4.5) | 34.8 (33.8 to 35.8) | 0.1 (-0.1 to 0.3) |
| 5 | NEAREST | 35.9 (35.0 to 36.9) | 0.61 (0.59 to 0.64) | 3.3 (2.7 to 3.9) | 30.6 (29.6 to 31.5) | 0.0 (0.0 to 0.0) |

## Demand (3 vehicles)

| Requests per hour | Policy | Completed per hour | Mean wait (min) | Longest wait (min) | Waiting at end |
|---|---|---|---|---|---|
| 24 | FIFO | 23.6 (22.6 to 24.7) | 1.40 (1.14 to 1.67) | 7.5 (5.5 to 9.6) | 0.2 (-0.1 to 0.6) |
| 24 | NEAREST | 23.7 (22.7 to 24.7) | 1.00 (0.88 to 1.13) | 8.7 (5.4 to 12.1) | 0.1 (-0.0 to 0.2) |
| 36 | FIFO | 35.9 (34.9 to 36.8) | 3.22 (2.58 to 3.86) | 15.2 (13.2 to 17.3) | 1.1 (0.0 to 2.2) |
| 36 | NEAREST | 36.0 (35.0 to 37.0) | 2.00 (1.73 to 2.27) | 21.5 (16.8 to 26.1) | 0.2 (-0.1 to 0.5) |
| 48 | FIFO | 46.7 (45.9 to 47.5) | 11.79 (8.27 to 15.32) | 29.6 (23.9 to 35.3) | 7.6 (1.8 to 13.4) |
| 48 | NEAREST | 47.0 (45.8 to 48.2) | 4.39 (3.94 to 4.84) | 49.2 (41.7 to 56.7) | 5.2 (2.8 to 7.6) |

## Aisle between fabric inspection and cutting closed (base scenario otherwise)

| Policy | Completed per hour | Mean wait (min) | Share of driving done empty (%) |
|---|---|---|---|
| FIFO | 35.7 (34.7 to 36.7) | 6.28 (5.32 to 7.25) | 64.9 (64.2 to 65.5) |
| NEAREST | 35.8 (34.8 to 36.8) | 3.34 (2.86 to 3.82) | 58.9 (58.0 to 59.9) |

## Checks

- Every request accounted for (created = completed + under way + waiting) in all 360 runs: yes.
- Every request passed through its states in order, never back in time: yes.
- Cases with a known answer (one vehicle and one request; nearest against longest-idle vehicle; charging time) are in `apps/factorytrack/tests/test_sim.py`.

## Not modelled

Vehicles blocking each other in aisles, station buffers filling up, breakdowns, shifts and breaks, people doing the transport, and any data from a real floor. Results depend on the made-up layout and demand; with other assumptions the size of the difference, and possibly its direction, may change.
