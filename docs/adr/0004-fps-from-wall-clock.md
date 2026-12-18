# 4. Compute average FPS from wall-clock time

Status: Accepted · recorded December 2026, when the decision was implemented.

## Context

The mean of per-frame FPS over-weights fast frames and makes stuttery runs look better than they are.

## Decision

`avg_fps` is frames divided by wall-clock time. Stutters are frames that are both above 2× the local 31-frame rolling median and at least 8 ms above it, so smooth scene changes do not count.

## Consequences

- Numbers match what tools like PresentMon users expect.
- Stutter detection has two tunable constants that are documented rather than hidden.
