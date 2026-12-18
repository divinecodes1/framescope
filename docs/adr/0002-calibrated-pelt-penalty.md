# 2. Calibrate the change-point penalty on data with no change

Status: Accepted · recorded December 2026, when the decision was implemented.

## Context

Trend detection across driver versions uses PELT. The textbook BIC-style penalty assumes independent data and produced too many false breaks.

## Decision

The penalty is 4σ²·log n with the pooled within-driver variance, and breaks are only allowed between driver versions. The factor was calibrated on null data: the textbook factor gave a 24% false-alarm rate, the chosen one about 5% (`test_pelt_null_false_alarm_rate`).

## Consequences

- Fewer false alarms at the cost of missing very small real shifts.
- The calibration is a test, so a future change that raises false alarms fails CI.
