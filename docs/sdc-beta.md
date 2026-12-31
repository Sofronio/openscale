# SDC Beta (Slope Drift Compensation)

Status: experimental beta for common OpenScale firmware. Default OFF.
No hardware certification is claimed for this upstream integration. Not release-qualified across board revisions or with real coffee workflows.

## User control and persistence

- Scale menu adds `SDC Beta o` directly below the existing Drift row. Square toggles
  it and persists it in NVS key `sdc_beta` under the `hds` namespace.
- Missing, malformed, or absent key reads as OFF. The key is optional and is not
  written eagerly by defaults or legacy migration, so SDC-off boots and existing
  upgrades keep the exact legacy micro-drift behavior.
- A failed NVS write leaves the runtime toggle and menu label unchanged.
- The existing Drift Comp setting is the master gate. Setting Drift to `Off`
  disables SDC and clears its state and compensation once; already-off samples
  short-circuit without clearing the large fit state every sample. Toggling SDC
  off clears its state and compensation; the OLED returns to `f_displayedValue`
  and transports always use `f_displayedValue`.
- SDC is compiled into stock firmware (not only SofronioDRS) and runs in weighing,
  pour-over and espresso paths through the shared pipeline.

## Algorithm and bounds

Ported from the tested standalone SofronioDRS Task 22/23 implementation without a
hard-coded slope. Parameters live in `include/parameter.h` and match the standalone
validation values:

- Dual-window OLS on raw weight samples every 1 s evaluation: short window 6 s
  (minimum 40 samples, fast path) and long window 20 s (minimum 80 samples, slow
  drift/reversal path). Buffer capacity 240 samples.
- Slope from regression (`sxy / sxx`), no fixed-rate fallback.
- Fit acceptance: residual RMS <= max(0.06 g, 2 x difference-noise floor);
  single-sample residual <= max(0.1 g, 4 x RMS); |slope| >= 4.5 x standard error
  (SE floors on first-difference noise scaled by sample count); |slope| in
  0.004..0.15 g/s (0.24..9 g/min).
- Long-window consistency gate: short and long slopes must have the same sign and
  |short| >= 0.5 x |long|.
- Two consecutive same-sign qualifying windows are required to qualify.
- While qualified, keep gates relax to 2 x RMS, 2.5 x SE and 2 x outlier limit;
  slope is EMA-smoothed with alpha 0.5 and integrated into compensation
  `comp += rate * dt`, clamped to +/-15 g.
- Recent fast-ramp veto: after the current valid sample is buffered and before
  integration/evaluation, a 2 s / minimum 12-sample fit uses the same
  noise-tolerant RMS bound, outlier bound and significance bound. When the
  recent slope is clean and `|slope| > 0.15 g/s` (checked explicitly because
  normal fit acceptance rejects slopes above 0.15), SDC clears qualified,
  candidate and rate, preserves accumulated compensation unless a jump/soft-jump/
  gap reset already fired, retains only the recent 2 s of buffer samples so an
  old transitional window cannot requalify, and skips integration/evaluation for
  that frame. Clean 0.16 g/s ramps of either sign from a plateau therefore do not
  create false compensation, while 0.03 and 0.005 g/s drift still qualify.
- Sign reversal unqualifies first, preserves accumulated compensation, and can
  re-confirm in the opposite direction, so post-removal reversal unwinds.
- Reset triggers: single-sample |delta| > 1.0 g; two consecutive same-direction
  samples each |delta| > 0.5 g; sample gap > 600 ms; invalid sample rejection;
  any existing `resetDriftCompensation()` call (tare, boot/quick zero, calibration
  finish, ADC discontinuity, sample-count change, drift setting change, SDC toggle);
  and Drift Comp Off / SDC Off.
- Mode changes (weighing/pour/espresso/DRS extraction) keep the raw-weight
  coordinate and compensation; invalid/gap/tare/calibration clear it. DRS extraction
  receives the total compensated weight, and dose recording stays on the internal
  legacy target.
- No double compensation: while SDC is qualified or has nonzero compensation,
  `updateDriftCompensation()` only synchronizes its reference and pauses micro-drift
  accumulation. Both compensations are subtracted once in the shared pipeline.
- Total compensation consumers audited: pipeline `temperature_compensated`, tracking
  and stable-output inputs, DRS extraction, grinder start/rearm weight, and serial
  status. DRS dose, grinder runtime and auto-off still use the internal legacy
  target and are not presentation-filtered.

After a fast-ramp veto, SDC requires a full 2 s with no further veto, then starts a fresh regression history at the latest sample. This avoids learning the trailing edge of intentional movement as thermal drift. Existing accumulated compensation is held; OLED presentation smoothing is bypassed during this guard.

## Presentation continuity (OLED-only)

Task 23 presentation behavior is ported in `include/display_continuity.h` and
applied only to the stock OLED weighing display in this integration. Internal
`f_displayedValue` stays the legacy pipeline target used by grinder runtime, DRS
dose/flow/extraction decisions, auto-off activity, zero-display recovery, debug
status, and all external transports. BLE 0xCE/USB weight packets, USB text
weight, the WebSocket snapshot/send path and ESP-NOW stay on `f_displayedValue`,
so external app/host outputs are unchanged in this patch. `f_presentedValue` is
only the smoothed stock OLED weight; when SDC Beta is off the OLED and redraw
signature use `f_displayedValue` directly, with no extra signature mix or
beta-only serial diagnostics. DRS OLED pages and DRS snapshots keep their
existing path. A future optional APP setting could let the user choose
raw/compensated/smoothed weight for transports; that selection is not implemented
here and transports remain legacy.

Bounds: 0.20 g deadband, 0.40 g hard error budget, 0.30 g/s slew, 0.60 g/s budget
slew, 0.40 g step bypass, 0.09 g fast-direction detection, 0.14 g zero snap,
5 s stale-hold bound, 1.5 s evidence grace, 20 s post-event quiet window, 600 ms
gap reset. Presentation is forced to bypass and reset when SDC is off, Drift Comp is
off, DRS is active, extraction is active, menu/calibration/debug/about/boot/quick
zero/ADC recovery/stable-output-off applies, or a mode change is detected. Reset
points cover tare, zero mismatch, ADC discontinuity and quick zero. Presentation
results never feed SDC fitting, integration, clamps, qualification, micro-drift,
container-like state (not present in stock OpenScale), flow, tare or dose.

## Scope of this branch

The stock experimental candidate contains only SDC, its menu/storage controls and
the stock OLED presentation layer. Normal BLE/USB/WebSocket/ESP-NOW weight
protocols remain unchanged. Raw-weight and temperature telemetry, special
build environments and their logger/tests are deliberately kept in the separate
`experimental/sdc-beta-diagnostics` branch. The algorithm is the same in both.

## Beta limits

- Known ambiguity: the 0.004..0.15 g/s slope band overlaps genuine slow loading. A
  real intentional slow pour or slow add in that band can be treated as drift while
  SDC is enabled. The recent 2 s clean fast-ramp veto catches slopes above 0.15 g/s
  (both signs) but cannot resolve the 0.004..0.15 g/s overlap. Use Drift Comp Off
  when that sensitivity is required.
- Fast movement above 0.15 g/s triggers the recent fast-ramp veto (no new
  compensation once vetoed and qualification/candidate/rate cleared; before the
  recent 2 s fit turns clean, an already-qualified rate can integrate for that
  short transition), and large steps (>1.0 g) or gaps >600 ms reset and clear
  compensation, but a single mid-size step (0.5..1.0 g) is designed not to reset
  on impulse noise and may briefly disturb qualification.
- Compensation starts only after confirmation; drift accumulated before qualification
  is only partially covered by legacy micro-drift. Reset events return output to the
  raw coordinate by up to the clamped compensation magnitude.
- Presentation continuity can hold up to the deadband and error budget; it is not a
  calibration or absolute-accuracy guarantee.
- This stock OpenScale port has host-test and verified image deployment coverage on an HDS 8.2.1 board. Its thermal compensation and menu behavior across hardware revisions and real brewing workflows still require validation. See the separate diagnostic branch for individual instrumented observations; they are not a release qualification.

## Evidence separation

Standalone SofronioDRS evidence (Task 22/23) is distinct from this upstream OpenScale
integration:

- Standalone DRS evidence: exact host tests against `display_continuity.h` (22/22),
  private Python model 119/119, and three Dec 30 PCB v8.1 plastic-fixture hot-load
  experiments. Those cover standalone DRS firmware only; they do not establish
  OpenScale/HDS behavior, metal-enclosure behavior, or absolute accuracy.
- Standalone prior metal HDS+TPU fixture observations (not native OpenScale and
  not a strict thermal A/B): old DRS display 226.6 -> 212.03 g versus Task 23
  stable 231.2 -> 231.2 g and CF 231.2 -> 217.9 g over 6 min with BLE gaps; on
  unload, -302.7 -> -302.6 g versus CF -302.7 -> -298.4 g with 5 min 12 s
  effective time. These are separate standalone fixture observations, not a
  controlled OpenScale thermal A/B.
- This OpenScale SDC beta change: host/source-level checks and a verified app-only deployment; functional hardware validation remains pending. Deterministic drift,
  removal reversal, intentional movement, fast-ramp veto (both signs, including
  after qualification), boundary, gap, invalid, tare, mode, OFF-legacy, OLED-only
  presentation, menu persistence and plugin patch context checks are in
  `tools/test_scale_drift_compensation.py`, `tools/test_sdc_beta_contract.py` and
  the updated existing host tests. Later instrumented trials belong to the separate diagnostics branch and are not production-candidate certification.

## Plugin context and catalog audit

No plugin manifests, patch files, or generated catalogs were changed. The
`plugins/pressensor/patches/main.patch` context remains compatible with the
modified `include/menu.h`, `include/parameter.h`, `src/hds.ino`, and test files;
`tools/test_sdc_beta_contract.py` checks its original-side context lines. The
`plugins/hds-drs/patches/v3.1.17.patch` and `v3.1.18.patch` legacy tag patches are
untouched, and `main` keeps the built-in DRS path. The existing plugin catalog was
not regenerated because no manifest or plugin asset changed.

## Verification commands

Run from the repository root:

```sh
python tools/test_scale_drift_compensation.py
python tools/test_sdc_beta_contract.py
python tools/test_storage_migration_contract.py
python tools/test_storage_migration_runtime.py
python tools/test_storage_reseal_runtime.py
python tools/test_menu_memory_contract.py
python tools/test_websocket_readings.py
python tools/test_grinder_rearm_runtime.py
python tools/test_grinder_ble_contract.py
python tools/test_grinder_feature_flag_contract.py
python tools/test_adc_sampling_runtime.py
python tools/test_energy_weight_output.py
python tools/test_menu_ble_weight_runtime.py
python tools/test_hds_drs_oled.py
python tools/test_battery_display_startup.py
python tools/test_energy_stage0_contract.py
python tools/check_energy_ble_redraw.py
python tools/test_decent_weight_frame_contract.py
python tools/test_plugin_catalog.py
python tools/test_plugin_ci_contract.py
python tools/test_ai_docs_contract.py
pio run -e esp32s3
pio run -e esp32s3-no-grinder
```


## Local verification (2026-12-31)

- Real C++ drift replay: 171/171 passed (150 original, 21 SDC scenarios), including both signs of 0.16 g/s real loading and post-loading plateau, preserving the prior 0.03 and 0.005 g/s thermal drift cases.
- PlatformIO native: 105/105 passed.
- Python regression scripts: 113/114 passed with GCC 16 and the repository-pinned Pillow 12.1.1 in an isolated environment. The sole remaining release-catalog test fails identically on unmodified upstream under macOS Bash 3.2 (unbound empty array), not a changed SDC path.
- Stock esp32s3 firmware built successfully, app image 1,892,624 bytes, SHA-256 f5c1bc1c147991db20785ecadb7ae4e5b30eafb4f575aa671439bfaf527dabe3. Pressensor main patch applies and plugin catalog checks pass.
- HDS 8.2.1 (16 MB flash, existing 8 MB layout): app-only flash completed at 115200 baud, write hash and independent verify-flash digest matched; partition table and OTA selector byte-identical afterward. No direct NVS, bootloader, filesystem or other application-slot writes. Actual calibration retention is not asserted beyond preserving its flash partition; boot can modify stored settings. High-speed readback failed, so no exact app-slot backup was obtained.
- Beta remains OFF by default. Further native OpenScale instrumented hot-load/unload observations, broader board coverage and actual brewing remain separate validation work.
