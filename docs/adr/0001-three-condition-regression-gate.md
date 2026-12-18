# 1. Call a regression only when three conditions hold

Status: Accepted · recorded December 2026, when the decision was implemented.

## Context

Frametimes are autocorrelated and noisy between runs. Treating frames as independent samples gives tiny p-values for changes that are only noise, and a single threshold on % change ignores uncertainty.

## Decision

A metric is a regression only if (1) the 95% CI of the % change is entirely on the worse side, (2) the Holm-adjusted Mann-Whitney p-value across the five metrics is below 0.05, and (3) the change is at least 2%. Runs are the unit of analysis when there are three or more per side; otherwise a moving-block bootstrap is used.

## Consequences

- Large changes without enough evidence are reported as inconclusive and ask for more runs.
- At least five runs per configuration are needed; with 3 vs 3 the test cannot reach p < 0.1.
