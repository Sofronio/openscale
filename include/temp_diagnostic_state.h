#ifndef TEMP_DIAGNOSTIC_STATE_H
#define TEMP_DIAGNOSTIC_STATE_H

#include <stdint.h>
#include "temp_diagnostic_math.h"

struct TempDiagnosticState {
  uint8_t phase = 0;
  bool hasPulled = false;
  unsigned long pullStartedAt = 0;
  unsigned long stepStartedAt = 0;
  unsigned long lastPollAt = 0;
  int16_t ntcCounts = 0;
  int16_t ntcTenths = TempDiagnosticInvalidTenths;
  int16_t mcuTenths = TempDiagnosticInvalidTenths;
  uint32_t sampleCount = 0;
  uint32_t invalidNtcCount = 0;
  uint32_t invalidMcuCount = 0;
};

#endif
