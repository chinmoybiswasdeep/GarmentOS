# FactoryTrack dispatch comparison (simulation)

Run 2026-12-24T19:54:19+00:00 on macOS-26.6-arm64-arm-64bit, arm. Engine `transport-sim-2`, layout `knit-floor` v1, seeds 1 to 20 (the optimiser's one setting was chosen on seeds 101 to 110). 1160 simulated shifts in 6.8 s.

**This is a simulation of a made-up floor.** The layout, demand, speeds, handling times and battery figures are assumptions written for the demo, not measurements. The results compare rules under those assumptions; they do not predict what a real fleet or a real team would do. No vehicle is controlled by this software, and the simulation says nothing about physical safety, which needs a site-specific assessment by qualified people.

## Policies

- **MANUAL**: People with trolleys: slower, no battery; the oldest request goes to the person free longest
- **FIFO**: First come, first served: the oldest request goes to the vehicle idle longest
- **NEAREST**: Nearest pair: the idle vehicle and waiting request closest to each other are matched first
- **OPTIMISED**: Assignment: at each decision, all idle vehicles and waiting requests are matched at once to minimise empty driving time less a credit for how long each request has waited (OR-Tools)

## Base scenario

3 vehicles (or 3 people for MANUAL); 36 transport requests per hour on average (Poisson arrivals on 11 weighted lanes), each due 15 minutes after it is raised; an 8-hour shift with the first 30 minutes discarded; vehicles at 1 m/s and people at 0.8 m/s along the shortest aisle path; 2 docks per station; 30 to 60 s to pick up and the same to drop off; 4000 m per charge, charging below 25%, 30 minutes from empty to full. A request waiting more than 20 minutes for pickup counts as starved.

Mean across seeds, with the 95% interval in brackets.

| Measure | MANUAL | FIFO | NEAREST | OPTIMISED |
|---|---|---|---|---|
| Requests completed per hour | 36.1 (35.1 to 37.0) | 35.9 (35.0 to 36.8) | 36.0 (35.0 to 37.0) | 36.0 (35.0 to 36.9) |
| Mean wait for pickup (min) | 1.86 (1.76 to 1.97) | 3.24 (2.60 to 3.89) | 2.00 (1.73 to 2.27) | 2.02 (1.73 to 2.30) |
| 95th percentile wait (min) | 4.53 (4.14 to 4.92) | 11.48 (9.32 to 13.65) | 7.57 (5.59 to 9.55) | 7.44 (5.83 to 9.04) |
| Longest wait (min) | 6.9 (6.2 to 7.6) | 15.4 (13.2 to 17.6) | 21.3 (16.6 to 26.1) | 13.1 (10.7 to 15.4) |
| Mean time from request to delivery (min) | 3.95 (3.84 to 4.05) | 5.21 (4.56 to 5.86) | 3.97 (3.70 to 4.24) | 3.99 (3.70 to 4.27) |
| Delivered by the due time (%) | 100.0 (100.0 to 100.0) | 94.6 (91.2 to 97.9) | 97.9 (96.9 to 99.0) | 98.7 (97.4 to 100.0) |
| Mean lateness (min) | 0.00 (0.00 to 0.00) | 0.18 (0.04 to 0.33) | 0.14 (0.06 to 0.22) | 0.04 (-0.01 to 0.09) |
| Requests waiting over 20 min (starved) | 0.0 (0.0 to 0.0) | 1.4 (-0.5 to 3.4) | 1.9 (0.7 to 3.0) | 0.3 (-0.3 to 0.9) |
| Distance travelled (km) | 22.67 (21.97 to 23.38) | 23.20 (22.42 to 23.98) | 19.98 (19.26 to 20.70) | 20.41 (19.74 to 21.07) |
| Share of travel done empty (%) | 66.8 (66.4 to 67.1) | 67.7 (67.3 to 68.1) | 62.3 (61.8 to 62.9) | 63.1 (62.6 to 63.6) |
| Time on jobs (%) | 65.0 (63.2 to 66.8) | 57.8 (56.2 to 59.5) | 54.1 (52.5 to 55.7) | 54.6 (53.0 to 56.1) |
| Time charging (%) | 0.0 (0.0 to 0.0) | 12.1 (11.4 to 12.9) | 10.6 (10.3 to 10.8) | 10.7 (10.4 to 11.1) |
| Mean wait for a free dock (s) | 0.0 (0.0 to 0.1) | 0.0 (0.0 to 0.1) | 0.0 (0.0 to 0.1) | 0.0 (0.0 to 0.0) |
| Mean requests waiting | 0.42 (0.35 to 0.49) | 1.42 (0.98 to 1.85) | 0.76 (0.58 to 0.93) | 0.76 (0.57 to 0.94) |
| Mean requests open (work in progress) | 2.37 (2.25 to 2.49) | 3.15 (2.67 to 3.63) | 2.38 (2.19 to 2.57) | 2.39 (2.18 to 2.61) |
| Requests still waiting at the end | 0.1 (-0.0 to 0.3) | 1.1 (-0.0 to 2.1) | 0.2 (-0.1 to 0.5) | 0.2 (-0.1 to 0.6) |

Each vehicle rule against MANUAL, seed by seed (rule minus MANUAL):

| Measure | FIFO minus MANUAL | NEAREST minus MANUAL | OPTIMISED minus MANUAL |
|---|---|---|---|
| Requests completed per hour | -0.2 (-0.3 to -0.1) | -0.1 (-0.1 to -0.0) | -0.1 (-0.2 to -0.0) |
| Mean wait for pickup (min) | 1.38 (0.81 to 1.95) | 0.14 (-0.13 to 0.40) | 0.15 (-0.11 to 0.42) |
| 95th percentile wait (min) | 6.95 (4.94 to 8.97) | 3.04 (1.01 to 5.07) | 2.91 (1.27 to 4.55) |
| Longest wait (min) | 8.5 (6.5 to 10.5) | 14.4 (9.5 to 19.3) | 6.1 (3.7 to 8.5) |
| Mean time from request to delivery (min) | 1.26 (0.69 to 1.84) | 0.02 (-0.24 to 0.29) | 0.04 (-0.22 to 0.30) |
| Delivered by the due time (%) | -5.4 (-8.8 to -2.1) | -2.1 (-3.1 to -1.0) | -1.3 (-2.6 to -0.0) |
| Mean lateness (min) | 0.18 (0.04 to 0.33) | 0.14 (0.06 to 0.22) | 0.04 (-0.01 to 0.09) |
| Requests waiting over 20 min (starved) | 1.4 (-0.5 to 3.4) | 1.9 (0.7 to 3.0) | 0.3 (-0.3 to 0.9) |
| Distance travelled (km) | 0.53 (0.25 to 0.81) | -2.69 (-3.00 to -2.38) | -2.27 (-2.54 to -2.00) |
| Share of travel done empty (%) | 0.9 (0.6 to 1.3) | -4.4 (-5.1 to -3.8) | -3.6 (-4.1 to -3.1) |
| Time on jobs (%) | -7.2 (-7.7 to -6.7) | -10.9 (-11.4 to -10.5) | -10.4 (-10.9 to -10.0) |
| Time charging (%) | 12.1 (11.4 to 12.9) | 10.6 (10.3 to 10.8) | 10.7 (10.4 to 11.1) |
| Mean wait for a free dock (s) | -0.0 (-0.0 to 0.0) | -0.0 (-0.0 to 0.0) | -0.0 (-0.0 to 0.0) |
| Mean requests waiting | 0.99 (0.62 to 1.37) | 0.33 (0.18 to 0.49) | 0.33 (0.17 to 0.50) |
| Mean requests open (work in progress) | 0.78 (0.40 to 1.15) | 0.01 (-0.15 to 0.16) | 0.02 (-0.14 to 0.18) |
| Requests still waiting at the end | 0.9 (-0.1 to 1.9) | 0.1 (-0.2 to 0.3) | 0.1 (-0.2 to 0.4) |

Mean wait for pickup against people with trolleys: FIFO worse; NEAREST no clear difference; OPTIMISED no clear difference. MANUAL never stops to charge, and breaks, fatigue and shift changes are not modelled, which flatters it.

## Does the optimiser improve on NEAREST?

OPTIMISED minus NEAREST on the same seeds. *better* or *worse* means the 95% interval of the paired difference excludes zero.

### 36 requests per hour (base)

| Measure | OPTIMISED minus NEAREST | For OPTIMISED |
|---|---|---|
| Requests completed per hour | -0.0 (-0.0 to 0.0) | no clear difference |
| Mean wait for pickup (min) | 0.02 (-0.21 to 0.24) | no clear difference |
| 95th percentile wait (min) | -0.13 (-1.74 to 1.48) | no clear difference |
| Longest wait (min) | -8.3 (-12.4 to -4.1) | better |
| Mean time from request to delivery (min) | 0.02 (-0.21 to 0.24) | no clear difference |
| Delivered by the due time (%) | 0.7 (-0.3 to 1.8) | no clear difference |
| Mean lateness (min) | -0.10 (-0.16 to -0.03) | better |
| Requests waiting over 20 min (starved) | -1.6 (-2.5 to -0.6) | better |
| Distance travelled (km) | 0.42 (0.22 to 0.63) | worse |
| Share of travel done empty (%) | 0.8 (0.4 to 1.2) | worse |
| Time on jobs (%) | 0.5 (0.2 to 0.7) | higher |
| Time charging (%) | 0.2 (-0.1 to 0.4) | no clear difference |
| Mean wait for a free dock (s) | -0.0 (-0.0 to 0.0) | no clear difference |
| Mean requests waiting | 0.00 (-0.13 to 0.13) | no clear difference |
| Mean requests open (work in progress) | 0.02 (-0.11 to 0.14) | no clear difference |
| Requests still waiting at the end | 0.1 (-0.1 to 0.2) | no clear difference |

Better: longest wait, mean lateness, requests waiting over 20 min.
Worse: distance travelled, share of travel done empty. No clear difference: requests completed per hour, mean wait for pickup, 95th percentile wait, mean time from request to delivery, delivered by the due time, time charging, mean wait for a free dock, mean requests waiting, mean requests open, requests still waiting at the end.

### 48 requests per hour (busy)

| Measure | OPTIMISED minus NEAREST | For OPTIMISED |
|---|---|---|
| Requests completed per hour | -0.1 (-0.4 to 0.2) | no clear difference |
| Mean wait for pickup (min) | 0.75 (0.29 to 1.20) | worse |
| 95th percentile wait (min) | -1.54 (-3.79 to 0.71) | no clear difference |
| Longest wait (min) | -29.3 (-37.6 to -21.1) | better |
| Mean time from request to delivery (min) | 0.75 (0.29 to 1.20) | worse |
| Delivered by the due time (%) | -3.0 (-6.5 to 0.5) | no clear difference |
| Mean lateness (min) | -0.42 (-0.69 to -0.15) | better |
| Requests waiting over 20 min (starved) | -4.8 (-11.5 to 1.8) | no clear difference |
| Distance travelled (km) | 0.88 (0.57 to 1.19) | worse |
| Share of travel done empty (%) | 1.4 (1.0 to 1.8) | worse |
| Time on jobs (%) | 1.1 (0.5 to 1.6) | higher |
| Time charging (%) | 0.4 (0.0 to 0.9) | worse |
| Mean wait for a free dock (s) | -0.0 (-0.1 to 0.0) | no clear difference |
| Mean requests waiting | 0.52 (0.15 to 0.89) | worse |
| Mean requests open (work in progress) | 0.55 (0.19 to 0.92) | worse |
| Requests still waiting at the end | 0.3 (-2.1 to 2.8) | no clear difference |

Better: longest wait, mean lateness.
Worse: mean wait for pickup, mean time from request to delivery, distance travelled, share of travel done empty, time charging, mean requests waiting, mean requests open. No clear difference: requests completed per hour, 95th percentile wait, delivered by the due time, requests waiting over 20 min, mean wait for a free dock, requests still waiting at the end.

At most decisions only one vehicle is free, so matching all idle vehicles at once rarely changes the choice; what changes it is the credit for waiting, which trades mean wait for shorter worst cases. It is a one-step assignment: it does not plan ahead for vehicles about to become free.

## How the credit for waiting was chosen (seeds 101 to 110)

| Requests per hour | Credit (s of driving per s waited) | Mean wait (min) | Longest wait (min) | Starved | On time (%) |
|---|---|---|---|---|---|
| 36 | NEAREST, for reference | 2.03 (1.54 to 2.53) | 20.7 (13.8 to 27.6) | 2.3 (-0.5 to 5.1) | 97.6 (95.4 to 99.7) |
| 36 | 0 | 2.11 (1.72 to 2.51) | 27.2 (20.0 to 34.3) | 3.6 (1.3 to 5.9) | 97.3 (96.0 to 98.7) |
| 36 | 0.1 | 2.18 (1.73 to 2.64) | 17.1 (13.2 to 21.1) | 1.3 (-0.1 to 2.7) | 97.5 (95.4 to 99.6) |
| 36 | 0.25 | 2.13 (1.79 to 2.47) | 14.9 (11.2 to 18.7) | 0.3 (-0.4 to 1.0) | 98.6 (97.0 to 100.1) |
| 36 | 0.5 | 2.48 (1.80 to 3.15) | 15.3 (10.7 to 19.8) | 2.6 (-1.8 to 7.0) | 97.4 (93.9 to 100.9) |
| 36 | 1 | 2.42 (1.85 to 2.99) | 13.6 (9.3 to 17.9) | 0.8 (-0.4 to 2.0) | 98.2 (95.3 to 101.1) |
| 36 | 2 | 2.46 (2.01 to 2.91) | 14.5 (10.7 to 18.3) | 0.8 (-0.4 to 2.0) | 98.7 (97.1 to 100.4) |
| 48 | NEAREST, for reference | 4.27 (3.48 to 5.06) | 46.9 (37.6 to 56.3) | 16.9 (9.1 to 24.7) | 91.0 (87.8 to 94.2) |
| 48 | 0 | 4.46 (3.49 to 5.43) | 56.9 (34.4 to 79.4) | 19.6 (8.1 to 31.1) | 90.3 (86.4 to 94.1) |
| 48 | 0.1 | 4.57 (3.23 to 5.92) | 23.2 (17.9 to 28.5) | 13.4 (-0.1 to 26.9) | 89.5 (82.6 to 96.4) |
| 48 | 0.25 | 5.03 (3.97 to 6.08) | 21.4 (18.4 to 24.4) | 9.6 (-1.3 to 20.5) | 88.8 (83.3 to 94.3) |
| 48 | 0.5 | 5.77 (4.51 to 7.03) | 21.2 (18.5 to 24.0) | 10.5 (-4.6 to 25.6) | 85.8 (78.9 to 92.7) |
| 48 | 1 | 7.15 (5.54 to 8.76) | 22.8 (19.3 to 26.3) | 23.4 (-0.4 to 47.2) | 79.6 (70.2 to 88.9) |
| 48 | 2 | 8.58 (6.37 to 10.79) | 24.9 (20.6 to 29.3) | 32.9 (5.8 to 60.0) | 74.2 (62.5 to 86.0) |

The engine's default is 0.25, chosen by reading this table (not by a formal search): at 36 requests per hour on these seeds it kept the mean wait close to NEAREST's while cutting the longest waits and starved requests. At 48 it already costs mean wait (see the busy comparison above), and larger credits cost more. A busier floor would need its own setting, or a rule that plans ahead.

## Fleet size (36 requests per hour)

| Vehicles | Policy | Completed per hour | Mean wait (min) | Longest wait (min) | On time (%) | Time on jobs (%) | Waiting at end |
|---|---|---|---|---|---|---|---|
| 2 | MANUAL | 34.8 (34.0 to 35.6) | 12.71 (8.88 to 16.55) | 29.4 (23.8 to 34.9) | 61.4 (48.7 to 74.2) | 94.4 (92.3 to 96.5) | 10.8 (5.5 to 16.2) |
| 2 | FIFO | 32.5 (31.8 to 33.2) | 26.96 (21.43 to 32.49) | 55.9 (47.8 to 63.9) | 25.9 (19.1 to 32.7) | 78.7 (77.2 to 80.3) | 27.9 (20.6 to 35.1) |
| 2 | NEAREST | 35.1 (34.1 to 36.1) | 8.49 (7.20 to 9.78) | 74.8 (62.7 to 86.8) | 77.7 (74.0 to 81.3) | 75.4 (73.7 to 77.0) | 7.4 (4.9 to 9.9) |
| 2 | OPTIMISED | 34.9 (33.9 to 35.8) | 12.66 (9.51 to 15.81) | 33.4 (28.8 to 37.9) | 58.2 (47.5 to 68.9) | 76.9 (75.1 to 78.7) | 9.3 (5.2 to 13.5) |
| 3 | MANUAL | 36.1 (35.1 to 37.0) | 1.86 (1.76 to 1.97) | 6.9 (6.2 to 7.6) | 100.0 (100.0 to 100.0) | 65.0 (63.2 to 66.8) | 0.1 (-0.0 to 0.3) |
| 3 | FIFO | 35.9 (35.0 to 36.8) | 3.24 (2.60 to 3.89) | 15.4 (13.2 to 17.6) | 94.6 (91.2 to 97.9) | 57.8 (56.2 to 59.5) | 1.1 (-0.0 to 2.1) |
| 3 | NEAREST | 36.0 (35.0 to 37.0) | 2.00 (1.73 to 2.27) | 21.3 (16.6 to 26.1) | 97.9 (96.9 to 99.0) | 54.1 (52.5 to 55.7) | 0.2 (-0.1 to 0.5) |
| 3 | OPTIMISED | 36.0 (35.0 to 36.9) | 2.02 (1.73 to 2.30) | 13.1 (10.7 to 15.4) | 98.7 (97.4 to 100.0) | 54.6 (53.0 to 56.1) | 0.2 (-0.1 to 0.6) |
| 4 | MANUAL | 36.0 (35.0 to 36.9) | 1.33 (1.29 to 1.37) | 4.5 (4.2 to 4.8) | 100.0 (100.0 to 100.0) | 48.9 (47.5 to 50.3) | 0.0 (0.0 to 0.0) |
| 4 | FIFO | 36.0 (35.0 to 36.9) | 1.36 (1.22 to 1.49) | 7.5 (5.9 to 9.1) | 99.9 (99.7 to 100.0) | 43.6 (42.4 to 44.9) | 0.0 (0.0 to 0.0) |
| 4 | NEAREST | 35.9 (34.9 to 36.9) | 0.90 (0.83 to 0.98) | 7.3 (5.2 to 9.4) | 99.9 (99.8 to 100.0) | 39.7 (38.5 to 40.9) | 0.5 (-0.2 to 1.2) |
| 4 | OPTIMISED | 35.9 (34.9 to 36.9) | 0.95 (0.83 to 1.07) | 6.7 (5.4 to 8.1) | 99.9 (99.6 to 100.1) | 39.7 (38.5 to 41.0) | 0.3 (-0.3 to 0.9) |
| 5 | MANUAL | 36.0 (35.0 to 37.0) | 1.21 (1.18 to 1.23) | 3.3 (3.1 to 3.6) | 100.0 (100.0 to 100.0) | 39.0 (37.8 to 40.1) | 0.0 (0.0 to 0.0) |
| 5 | FIFO | 36.0 (35.0 to 36.9) | 1.03 (0.99 to 1.07) | 4.0 (3.3 to 4.6) | 100.0 (100.0 to 100.0) | 34.8 (33.8 to 35.8) | 0.1 (-0.1 to 0.3) |
| 5 | NEAREST | 35.9 (35.0 to 36.9) | 0.61 (0.59 to 0.64) | 3.3 (2.8 to 3.9) | 100.0 (100.0 to 100.0) | 30.6 (29.6 to 31.5) | 0.0 (0.0 to 0.0) |
| 5 | OPTIMISED | 35.9 (35.0 to 36.9) | 0.65 (0.61 to 0.70) | 4.2 (3.2 to 5.1) | 100.0 (100.0 to 100.0) | 30.6 (29.7 to 31.6) | 0.0 (0.0 to 0.0) |

## Demand (3 vehicles)

| Requests per hour | Policy | Completed per hour | Mean wait (min) | Longest wait (min) | Starved | Waiting at end |
|---|---|---|---|---|---|---|
| 24 | MANUAL | 23.7 (22.7 to 24.7) | 1.35 (1.30 to 1.40) | 4.8 (4.4 to 5.2) | 0.0 (0.0 to 0.0) | 0.1 (-0.1 to 0.2) |
| 24 | FIFO | 23.6 (22.6 to 24.7) | 1.40 (1.14 to 1.67) | 7.5 (5.5 to 9.6) | 0.0 (0.0 to 0.0) | 0.2 (-0.1 to 0.6) |
| 24 | NEAREST | 23.7 (22.7 to 24.7) | 1.01 (0.88 to 1.13) | 8.7 (5.4 to 12.1) | 0.2 (-0.2 to 0.7) | 0.1 (-0.0 to 0.2) |
| 24 | OPTIMISED | 23.7 (22.6 to 24.7) | 1.00 (0.87 to 1.13) | 5.9 (4.8 to 7.0) | 0.0 (0.0 to 0.0) | 0.2 (-0.2 to 0.7) |
| 36 | MANUAL | 36.1 (35.1 to 37.0) | 1.86 (1.76 to 1.97) | 6.9 (6.2 to 7.6) | 0.0 (0.0 to 0.0) | 0.1 (-0.0 to 0.3) |
| 36 | FIFO | 35.9 (35.0 to 36.8) | 3.24 (2.60 to 3.89) | 15.4 (13.2 to 17.6) | 1.4 (-0.5 to 3.4) | 1.1 (-0.0 to 2.1) |
| 36 | NEAREST | 36.0 (35.0 to 37.0) | 2.00 (1.73 to 2.27) | 21.3 (16.6 to 26.1) | 1.9 (0.7 to 3.0) | 0.2 (-0.1 to 0.5) |
| 36 | OPTIMISED | 36.0 (35.0 to 36.9) | 2.02 (1.73 to 2.30) | 13.1 (10.7 to 15.4) | 0.3 (-0.3 to 0.9) | 0.2 (-0.1 to 0.6) |
| 48 | MANUAL | 47.6 (46.6 to 48.7) | 4.06 (3.30 to 4.83) | 13.3 (11.7 to 15.0) | 1.2 (-1.3 to 3.7) | 1.8 (0.8 to 2.8) |
| 48 | FIFO | 46.7 (45.9 to 47.5) | 11.89 (8.36 to 15.41) | 29.7 (24.1 to 35.2) | 79.0 (34.0 to 124.0) | 7.8 (2.1 to 13.6) |
| 48 | NEAREST | 47.1 (45.9 to 48.3) | 4.38 (3.88 to 4.88) | 50.8 (41.9 to 59.7) | 15.3 (11.2 to 19.5) | 4.6 (2.5 to 6.7) |
| 48 | OPTIMISED | 47.0 (45.8 to 48.3) | 5.13 (4.42 to 5.83) | 21.4 (19.0 to 23.9) | 10.5 (3.4 to 17.6) | 5.0 (2.6 to 7.3) |
| 60 | MANUAL | 54.4 (53.8 to 54.9) | 26.38 (21.60 to 31.16) | 50.0 (42.4 to 57.6) | 274.1 (234.1 to 314.1) | 43.8 (35.0 to 52.5) |
| 60 | FIFO | 49.1 (48.6 to 49.6) | 45.20 (39.82 to 50.58) | 87.5 (78.5 to 96.5) | 360.2 (338.2 to 382.2) | 83.0 (72.5 to 93.6) |
| 60 | NEAREST | 58.2 (57.2 to 59.2) | 10.25 (9.07 to 11.43) | 107.3 (93.8 to 120.8) | 68.4 (57.3 to 79.5) | 12.1 (7.7 to 16.4) |
| 60 | OPTIMISED | 57.1 (56.3 to 57.8) | 17.42 (13.84 to 21.00) | 37.9 (32.5 to 43.4) | 159.4 (105.4 to 213.4) | 20.6 (13.5 to 27.6) |

Where completions fall short of arrivals the queue grows through the shift, so those rows show saturation rather than a steady state and depend on the shift length.

## Aisle between fabric inspection and cutting closed (base scenario otherwise)

| Policy | Completed per hour | Mean wait (min) | Travel empty (%) |
|---|---|---|---|
| MANUAL | 36.0 (35.1 to 37.0) | 3.05 (2.73 to 3.37) | 63.8 (63.2 to 64.5) |
| FIFO | 35.7 (34.7 to 36.7) | 6.18 (5.22 to 7.14) | 64.9 (64.2 to 65.6) |
| NEAREST | 35.8 (34.8 to 36.8) | 3.36 (2.88 to 3.84) | 59.0 (58.0 to 60.0) |
| OPTIMISED | 35.8 (34.7 to 36.8) | 3.67 (3.18 to 4.15) | 59.3 (58.4 to 60.3) |

## One dock per station (base scenario otherwise)

| Policy | Completed per hour | Mean wait (min) | Wait for a dock (s) |
|---|---|---|---|
| MANUAL | 36.1 (35.1 to 37.0) | 1.96 (1.85 to 2.07) | 3.5 (3.1 to 3.8) |
| FIFO | 35.8 (34.9 to 36.7) | 3.21 (2.66 to 3.76) | 3.3 (3.0 to 3.6) |
| NEAREST | 36.0 (35.0 to 37.0) | 1.99 (1.75 to 2.22) | 3.1 (2.7 to 3.4) |
| OPTIMISED | 36.0 (35.0 to 36.9) | 2.20 (1.94 to 2.46) | 3.4 (3.0 to 3.7) |

## Walking speed for MANUAL (base scenario otherwise)

| Walking speed (m/s) | MANUAL mean wait (min) | NEAREST mean wait (min) | NEAREST minus MANUAL |
|---|---|---|---|
| 0.6 | 3.26 (2.88 to 3.65) | 2.00 (1.73 to 2.27) | -1.26 (-1.66 to -0.86) |
| 0.8 | 1.86 (1.76 to 1.97) | 2.00 (1.73 to 2.27) | 0.14 (-0.13 to 0.40) |
| 1 | 1.34 (1.28 to 1.41) | 2.00 (1.73 to 2.27) | 0.66 (0.40 to 0.91) |

How much the vehicles gain over people depends heavily on this assumption; it would have to be measured on a real floor before a comparison is used for a decision.

## Scenarios the engine refuses

| Scenario | Answer |
|---|---|
| Battery of 500 m | the battery reserve (125 m) must be at least 418 m |
| Aisles FIN-QC and QC-PACK both closed | closing those aisles cuts off part of the floor: WH-RAW->QC, FAB-IN->QC, CUT->QC, SEW-A->QC |
| An aisle that does not exist | WH-RAW-QC is not an aisle of the layout |
| No docks | docks_per_station must be 1 to 10 |

## Checks

- Every request accounted for (created = completed + under way + waiting) in all 1160 runs: yes.
- Every request passed through its states in order, never back in time: yes.
- The base comparison run twice gave identical results: yes.
- Impossible scenarios refused: yes.
- Cases with a known answer (one vehicle and one request; manual handling; nearest against longest-idle; the optimiser's matching; a shared dock; lateness and starvation; charging time; replay along the aisles) are in `apps/factorytrack/tests/test_sim.py`.

Intervals are symmetric t intervals; a lower bound below zero for a count or a share only means zero cannot be ruled out.

## Not modelled

Vehicles blocking each other in aisles, station buffers filling up, breakdowns, shifts and breaks, loads that need more than one trip, physical safety, and any data from a real floor. Results depend on the made-up layout and demand; with other assumptions the size of a difference, and possibly its direction, may change.
