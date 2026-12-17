# Sequential discovery protocol

This offline Python library controls sampling, the discovery stopping rule, a blind audit and confirmation. The parent discovery folder provides a separate screening adapter for building Studio reports. A report alone does not certify that a run met the statistical criteria below.

## Run the demonstration

Use Python 3.10 or later from this directory. The synthetic demonstration runs on the standard library. Install pytest for the tests. The optional raster helper uses NumPy when available.

```sh
python3 sidewalk_demo.py "$(mktemp -d)"
python3 -m pytest -q tests
```

The demonstration replays scripted assessments on invented windows. It exercises the gates and writes a JSON record and Markdown report. Its proposed types and outcomes are examples. It performs no model inference and includes no research imagery or city-specific records.

## Run design

1. Define the population, the focal feature, the uncertainty thresholds and the independent sampling unit before observing outcomes. Use `sidewalk_config.CityConfig` and call `validate()`. The demonstration's sector count and band cuts are illustrative.
2. Create `sidewalk_frame.Block` rows with real tile IDs, adjoining context IDs, stable feature IDs and corridor groups. Call `partition_frame`, `check_capacity`, `check_spatial_separation` and `reproduce_partition`. Resolve all cross-partition overlap before screening. A group stays in one partition. Multiple windows within a corridor may still be dependent. The simplest statistical design uses one independent opportunity per corridor.
3. Use only the development partition to calibrate novelty decisions, repeatability and unresolved-case limits with `sidewalk_calibration`. Lock the model, prompts, settings, catalogue and draw order. The supplied `ScriptedBackend` is a test double. A real `LocalVisionAgent` requires a trusted local backend supplied by the caller. The caller controls the files and inference environment. Keep prompts, images, run records and model logs private.
4. Follow the order in `sidewalk_discovery.DiscoveryRun`. Explore across sectors and uncertainty bands, then open the formal stream with the first frozen catalogue. Every draw spends budget. Unresolved cases and duplicates do not increment the zero-novelty counter. A proposed novelty pauses it for verification. A verified novelty or material change starts a new attempt on fresh windows.
5. Use `sidewalk_audit.AuditSession` on the reserved audit partition. The protocol stores evidence for each available layer and withholds agent findings until judgments lock. Its formal endpoint is separate from Studio's single combined feature judgment and small quality check. A short interface audit cannot establish the full bound.
6. Compare definitions with a registry after a successful freeze. `sidewalk_confirm.recurrence_gate` checks occurrence across independent blocks and positive agreement between two raters. `error_susceptibility` compares binary outcomes with and without each condition, retaining correctly mapped opportunities in the denominators. Supply fresh controls matched on sector, image quality and uncertainty. The estimated contrasts are unadjusted, with block-level uncertainty and Holm correction. Shared blocks contribute paired scores. The large-sample approximation needs enough independent blocks. Sparse or zero-variance contrasts remain provisional. Registry publication here records an in-memory decision.

## Interpret a stopping decision

```python
from sidewalk_stats import attempt_boundary, audit_size, zero_finding_upper_bound

assert [attempt_boundary(j) for j in (1, 2, 3)] == [86, 107, 121]
assert audit_size() == 72
assert zero_finding_upper_bound(72) < 0.05
```

The defaults allocate 2.5% to all discovery attempts and 2.5% to a separate fixed audit. For attempt j, the allocation is 0.025 / (j × (j + 1)). The boundary is the smallest n with 0.95ⁿ at or below that allocation. This controls the chance of an early freeze when each fresh assessable draw has at least a 5% conditional chance of a verified novelty under the locked rules. The fixed audit requires 72 assessable independent draws and zero verified uncatalogued findings. For uniform finite sampling without replacement, `hypergeometric_zero_probability` evaluates the corresponding zero-hit probability.

The claim concerns what the specified procedure detects on the eligible, assessable frame. An agent can overlook systematic errors. Rare and localized conditions may be missed. Cell-balanced exploration is separate from the randomized formal stream. A budget-limited run that never reaches its boundary retains a provisional catalogue and reports saturation unestablished.
