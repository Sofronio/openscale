#ifndef TEMP_DIAGNOSTIC_H
#define TEMP_DIAGNOSTIC_H

#if defined(HDS_SDC_TEMP_DIAGNOSTIC) && HDS_SDC_TEMP_DIAGNOSTIC && defined(ADS1115ADC)
#define HDS_SDC_TEMP_DIAGNOSTIC_ACTIVE 1

#include "temp_diagnostic_math.h"

constexpr unsigned long TempDiagnosticPullIntervalMs = 1000;
constexpr unsigned long TempDiagnosticStepTimeoutMs = 15;
constexpr unsigned long TempDiagnosticPollIntervalMs = 1;
constexpr uint8_t TempDiagnosticPhaseIdle = 0;
constexpr uint8_t TempDiagnosticPhaseAin2 = 1;
constexpr uint8_t TempDiagnosticPhaseAin3 = 2;

inline uint16_t tempDiagnosticConfig(uint16_t mux) {
  return ADS1X15_REG_CONFIG_OS_SINGLE | mux | GAIN_ONE |
         ADS1X15_REG_CONFIG_MODE_SINGLE | RATE_ADS1115_860SPS |
         ADS1X15_REG_CONFIG_CQUE_NONE;
}

inline bool tempDiagnosticStartConversion(uint16_t mux) {
  const uint16_t config = tempDiagnosticConfig(mux);
  Wire.beginTransmission(ADS1X15_ADDRESS);
  Wire.write(ADS1X15_REG_POINTER_CONFIG);
  Wire.write((uint8_t)(config >> 8));
  Wire.write((uint8_t)config);
  return Wire.endTransmission() == 0;
}

enum class TempDiagnosticPollResult : uint8_t { Pending, Ready, Failed };

inline TempDiagnosticPollResult tempDiagnosticPollConversion(uint16_t mux, int16_t &counts) {
  const uint16_t config = tempDiagnosticConfig(mux);
  uint16_t status = 0;
  if (!readBatteryRegister(ADS1X15_REG_POINTER_CONFIG, status)) {
    return TempDiagnosticPollResult::Failed;
  }
  if (!(status & ADS1X15_REG_CONFIG_OS_MASK)) return TempDiagnosticPollResult::Pending;
  if (status != config) return TempDiagnosticPollResult::Failed;
  uint16_t raw = 0;
  if (!readBatteryRegister(ADS1X15_REG_POINTER_CONVERT, raw)) {
    return TempDiagnosticPollResult::Failed;
  }
  counts = static_cast<int16_t>(raw);
  return TempDiagnosticPollResult::Ready;
}

inline bool tempDiagnosticBoardEligible() {
  return !b_hasFuelGauge && fuelGaugeLegacyHardware();
}

inline void tempDiagnosticFinishSample(bool ntcReadValid, int16_t ntcCounts, int16_t railCounts) {
  TempDiagnosticState &state = tempDiagnosticState;
  const int16_t ntcTenths = ntcReadValid
      ? tempDiagnosticNtcTenthsFromCounts(ntcCounts, railCounts)
      : TempDiagnosticInvalidTenths;
  const int16_t mcuTenths = tempDiagnosticEncodeTenths(temperatureRead());
  state.ntcTenths = ntcTenths;
  state.mcuTenths = mcuTenths;
  state.sampleCount++;
  if (ntcTenths == TempDiagnosticInvalidTenths) state.invalidNtcCount++;
  if (mcuTenths == TempDiagnosticInvalidTenths) state.invalidMcuCount++;
  state.phase = TempDiagnosticPhaseIdle;
  sendBleTempDiagnostic();
}

inline void serviceTempDiagnostic() {
  TempDiagnosticState &state = tempDiagnosticState;
  if (!tempDiagnosticBoardEligible()) {
    state.phase = TempDiagnosticPhaseIdle;
    return;
  }
  const unsigned long now = millis();
  if (state.phase == TempDiagnosticPhaseIdle) {
    if (state.hasPulled && now - state.pullStartedAt < TempDiagnosticPullIntervalMs) {
      return;
    }
    state.hasPulled = true;
    state.pullStartedAt = now;
    if (!tempDiagnosticStartConversion(ADS1X15_REG_CONFIG_MUX_SINGLE_2)) {
      tempDiagnosticFinishSample(false, 0, 0);
      return;
    }
    state.phase = TempDiagnosticPhaseAin2;
    state.stepStartedAt = now;
    state.lastPollAt = now;
    return;
  }
  if (now - state.lastPollAt < TempDiagnosticPollIntervalMs) return;
  state.lastPollAt = now;
  const uint16_t mux = state.phase == TempDiagnosticPhaseAin2
      ? ADS1X15_REG_CONFIG_MUX_SINGLE_2
      : ADS1X15_REG_CONFIG_MUX_SINGLE_3;
  int16_t counts = 0;
  const TempDiagnosticPollResult result = tempDiagnosticPollConversion(mux, counts);
  if (result == TempDiagnosticPollResult::Pending) {
    if (now - state.stepStartedAt <= TempDiagnosticStepTimeoutMs) return;
    tempDiagnosticFinishSample(false, 0, 0);
    return;
  }
  if (result == TempDiagnosticPollResult::Failed) {
    tempDiagnosticFinishSample(false, 0, 0);
    return;
  }
  if (state.phase == TempDiagnosticPhaseAin2) {
    state.ntcCounts = counts;
    if (!tempDiagnosticStartConversion(ADS1X15_REG_CONFIG_MUX_SINGLE_3)) {
      tempDiagnosticFinishSample(false, 0, 0);
      return;
    }
    state.phase = TempDiagnosticPhaseAin3;
    state.stepStartedAt = now;
    state.lastPollAt = now;
    return;
  }
  tempDiagnosticFinishSample(true, state.ntcCounts, counts);
}

#endif
#endif
