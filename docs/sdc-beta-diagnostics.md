# SDC Beta diagnostic firmware

This child branch inherits the exact production-candidate SDC implementation,
thresholds, menu and persistence from `experimental/sdc-beta`. It is a laboratory
instrumentation variant, not an ordinary scale firmware distribution. See
[SDC Beta](sdc-beta.md) for the algorithm, known slow-load ambiguity, hardware
limits, and the stock-only OLED presentation.

## Build and packet contract

- `pio run -e esp32s3-sdc-raw`: keeps the ordinary CE frame and adds one CF frame
  at each existing weight-notification interval. CF is signed tenth-gram ADC-converted,
  tare-adjusted weight before SDC, tracking and presentation, not native ADC counts.
  CE remains the compensated internal weight, not the stock OLED presentation shim.
- `pio run -e esp32s3-sdc-temp`: inherits raw diagnostics and adds approximately
  one D0 sample/second on eligible legacy ADS1115 boards (no fuel gauge). It polls
  AIN2 for the board NTC and AIN3 for measured rail voltage. The divider model is
  10k pullup/10k NTC, B3380, 4.096V PGA; nonphysical rail/resistance/temperature
  values are explicitly invalid. MCU temperature uses the built-in sensor.
- 7-byte model 03 notifications: byte1 opcode, bytes2–3 weight for CE/CF or
  NTC temperature for D0; bytes4–5 zero for CF or MCU temperature for D0; byte6
  XOR across bytes0–5. Values are signed big-endian tenths; D0 0x8000 is invalid.
  The diagnostic 0xD0 is local board/MCU temperature, not the load-cell temperature
  or water temperature. Neither temperature feeds SDC, nor does the diagnostic
  branch alter any compensation parameter or logic.
- Legacy hardware detection gates D0; no D0 on unsupported boards. ADC conversion
  service is a loop-owned bounded asynchronous state machine, no hidden additional
  ADS1232 weight conversion; existing heartbeat/connection gate used for telemetry.
  Instrumentation itself may change timing; do not claim an identical firmware binary.

## Local logging and tests

Install Bleak in an isolated Python environment only if needed. Use a fresh private
output directory and an exact operator-identified device UUID:
`python3 tools/sdc_temp_logger.py <UUID> <new-private-output-dir> --seconds 1800`.
A `--tare-file` sentinel is optional and must be created only for an explicitly
authorized, stable tare. No automatic tare, pairing, interpolating gaps, or
multiple-device scans are implied. Keep raw logs including device identifiers
private. Preserve actual phase boundaries, valid samples, and disconnections.

Offline checks from the diagnostics checkout:
```sh
python tools/test_sdc_raw_diagnostic.py
python tools/test_sdc_temp_firmware.py
python tools/test_sdc_temp_logger.py
python tools/test_ble_subscription_contract.py
python tools/test_scale_drift_compensation.py
python tools/test_sdc_beta_contract.py
```
Do not flash merely because a build succeeds.

## Hardware evidence boundaries

A Dec31 controlled HDS 8.3.1 diagnostic hot-kettle test (no TPU) showed about
13.8g CF endpoint drift while CE moved 0.1g during the six-minute loaded phase;
after removal CE stayed constant while CF recovered 2.8g over six minutes.
These are apparent endpoint reductions on one instrumented setup, not absolute
accuracy. The load phase includes a 31.3s BLE gap and the unload phase a 3s
logger continuation gap; never interpolate these. Board and chip temperatures
lag the force/thermal path, and are not proof of causation. Separate pad/no-pad
conditions used different thermal input, so cannot establish a controlled
material comparison. The user-observed bench improvement warrants further
validation across hardware, real coffee, genuine slow loading and repeated cycles.
Detailed evidence/plots are separate local artifacts for review; no device IDs or
raw logs are included in this source commit. Do not release this firmware.
