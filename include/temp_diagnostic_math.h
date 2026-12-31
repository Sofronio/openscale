#ifndef TEMP_DIAGNOSTIC_MATH_H
#define TEMP_DIAGNOSTIC_MATH_H

#include <math.h>
#include <stdint.h>

constexpr uint8_t TempDiagnosticOpcode = 0xD0;
constexpr int16_t TempDiagnosticInvalidTenths = static_cast<int16_t>(0x8000);
constexpr float TempDiagnosticAdsFullScaleVolts = 4.096f;
constexpr float TempDiagnosticAdsCounts = 32768.0f;
constexpr float TempDiagnosticAdsVoltsPerCount =
    TempDiagnosticAdsFullScaleVolts / TempDiagnosticAdsCounts;
constexpr float TempDiagnosticPullupOhms = 10000.0f;
constexpr float TempDiagnosticNtcNominalOhms = 10000.0f;
constexpr float TempDiagnosticNtcNominalKelvin = 298.15f;
constexpr float TempDiagnosticNtcBetaKelvin = 3380.0f;
constexpr float TempDiagnosticKelvinOffset = 273.15f;
constexpr float TempDiagnosticMinRailVolts = 2.5f;
constexpr float TempDiagnosticMaxRailVolts = 3.6f;
constexpr float TempDiagnosticMinNtcVolts = 0.05f;
constexpr float TempDiagnosticMinRailDropVolts = 0.05f;
constexpr float TempDiagnosticMinResistanceOhms = 100.0f;
constexpr float TempDiagnosticMaxResistanceOhms = 2000000.0f;
constexpr float TempDiagnosticMinCelsius = -40.0f;
constexpr float TempDiagnosticMaxCelsius = 125.0f;

inline bool tempDiagnosticNtcResistanceOhms(
    float ntcVolts, float railVolts, float &resistanceOhms) {
  if (!isfinite(ntcVolts) || !isfinite(railVolts)) return false;
  if (railVolts < TempDiagnosticMinRailVolts || railVolts > TempDiagnosticMaxRailVolts) {
    return false;
  }
  if (ntcVolts <= TempDiagnosticMinNtcVolts) return false;
  if (railVolts - ntcVolts <= TempDiagnosticMinRailDropVolts) return false;
  const float ohms = TempDiagnosticPullupOhms * ntcVolts / (railVolts - ntcVolts);
  if (!isfinite(ohms) ||
      ohms < TempDiagnosticMinResistanceOhms ||
      ohms > TempDiagnosticMaxResistanceOhms) {
    return false;
  }
  resistanceOhms = ohms;
  return true;
}

inline bool tempDiagnosticNtcCelsiusFromResistance(float resistanceOhms, float &celsius) {
  if (!isfinite(resistanceOhms) || resistanceOhms <= 0.0f) return false;
  const float inverseKelvin =
      1.0f / TempDiagnosticNtcNominalKelvin +
      logf(resistanceOhms / TempDiagnosticNtcNominalOhms) / TempDiagnosticNtcBetaKelvin;
  if (!isfinite(inverseKelvin) || inverseKelvin <= 0.0f) return false;
  const float value = 1.0f / inverseKelvin - TempDiagnosticKelvinOffset;
  if (!isfinite(value) ||
      value < TempDiagnosticMinCelsius ||
      value > TempDiagnosticMaxCelsius) {
    return false;
  }
  celsius = value;
  return true;
}

inline int16_t tempDiagnosticEncodeTenths(float celsius) {
  if (!isfinite(celsius) ||
      celsius < TempDiagnosticMinCelsius ||
      celsius > TempDiagnosticMaxCelsius) {
    return TempDiagnosticInvalidTenths;
  }
  const long tenths = lroundf(celsius * 10.0f);
  if (tenths < -32767L || tenths > 32767L) return TempDiagnosticInvalidTenths;
  return static_cast<int16_t>(tenths);
}

inline int16_t tempDiagnosticNtcTenthsFromCounts(int16_t ntcCounts, int16_t railCounts) {
  const float ntcVolts = static_cast<float>(ntcCounts) * TempDiagnosticAdsVoltsPerCount;
  const float railVolts = static_cast<float>(railCounts) * TempDiagnosticAdsVoltsPerCount;
  float resistanceOhms = 0.0f;
  if (!tempDiagnosticNtcResistanceOhms(ntcVolts, railVolts, resistanceOhms)) {
    return TempDiagnosticInvalidTenths;
  }
  float celsius = 0.0f;
  if (!tempDiagnosticNtcCelsiusFromResistance(resistanceOhms, celsius)) {
    return TempDiagnosticInvalidTenths;
  }
  return tempDiagnosticEncodeTenths(celsius);
}

#endif
