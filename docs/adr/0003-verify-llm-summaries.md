# 3. Verify LLM summaries instead of trusting them

Status: Accepted · recorded December 2026, when the decision was implemented.

## Context

An LLM summary of a regression table is readable but can misquote numbers or call noise a regression.

## Decision

The model receives only the evidence table and returns schema-valid JSON. Every claim is then checked: cited ids must exist, every percentage must match a cited row's change or CI bound (±0.15 pp), and the word regression requires a cited row with that verdict. Failing claims are kept but marked `grounded: false`, and the grounding rate is stored. Without credentials a deterministic template is used.

## Consequences

- Readers can see which sentences are backed by data.
- Some correct but loosely worded claims are flagged as ungrounded.
