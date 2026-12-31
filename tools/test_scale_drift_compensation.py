import os
from pathlib import Path
import shutil
import subprocess
import tempfile


ROOT = Path(__file__).resolve().parents[1]
THRESHOLDS = ("0", "0.05", "0.075", "0.1", "0.2")
SCENARIOS = ("additions", "impacts", "tails", "removals", "small", "noise", "tare",
             "mode", "adc", "drift-positive", "drift-negative", "plateaus-500",
             "plateaus-800", "plateaus-1000", "zero-positive", "zero-negative", "rescue",
             "slow-load", "settling-age")
FAST_SCENARIOS = ("additions", "impacts", "tails", "small", "drift-positive", "drift-negative",
                  "plateaus-800", "zero-positive", "zero-negative", "rescue", "slow-load")
SDC_SCENARIOS = ("sdc-drift-positive", "sdc-drift-negative", "sdc-removal-reversal",
                 "sdc-step-large", "sdc-step-small", "sdc-soft-jump", "sdc-pour-fast",
                 "sdc-fast-ramp-positive", "sdc-fast-ramp-negative",
                 "sdc-fast-ramp-qualified-positive", "sdc-fast-ramp-qualified-negative",
                 "sdc-slow-boundary", "sdc-maxcomp-clamp", "sdc-gap", "sdc-invalid",
                 "sdc-master-off", "sdc-toggle-off", "sdc-tare-reset",
                 "sdc-mode-change", "sdc-presentation", "sdc-off-legacy")


CPP_PREFIX = r"""
#include <cmath>
#include <cfloat>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <iostream>
#include <iomanip>
#include <string>
#include "display_continuity.h"
#define HDS_ENABLE_GRINDER 0
#define HDS_ENABLE_ENERGY_MENU 0
constexpr unsigned long WEIGHT_BASE_INTERVAL_MS = 100;
unsigned long clockValue = 100;
unsigned long sampleInterval = 100;
unsigned long lastSampleMs = 0;
bool invalidReading = false;
bool b_menu = false;
bool b_calibration = false;
bool b_debug = false;
bool b_showAbout = false;
bool b_extraction = false;
int b_mode = 0;
unsigned long millis() { return clockValue; }
void delay(unsigned long) {}
struct QuietSerial {
    template<typename T> void print(T) {}
    template<typename T> void print(T, int) {}
    template<typename T> void println(T) {}
    template<typename T> void println(T, int) {}
    void println() {}
    void printf(const char*, ...) {}
} Serial;
struct FakeScale {
    float raw = 0;
    bool tareDone = false;
    bool ready = true;
    int samples = 1;
    bool update() { return ready; }
    bool getSignalTimeoutFlag() { return false; }
    float getData() { return raw; }
    int getSamplesInUse() { return samples; }
    bool getTareStatus() {
        const bool completed = tareDone;
        tareDone = false;
        return completed;
    }
    void powerDown() {}
    void powerUp() {}
} scale;
float f_displayedValue = 0;
bool b_bootTare = false;
bool b_tapTraceEnabled = false;
bool b_bootFreshTarePending = false;
bool b_weight_quick_zero = false;
unsigned long t_tareStatus = 0;
unsigned long t_quickZeroStart = 0;
char c_weight[10];
int i_decimal_precision = 1;
void resetAdcRecoveryState() {}
bool acceptScaleReading(float value) { return !invalidReading && std::isfinite(value); }
void updatePressSampling() {}
bool refreshScaleDatasetAfterDiscontinuity(const char*) { return true; }
bool tareScaleWhenAdcReady(const char*) { return true; }
void resetScaleOutputAfterAdcDiscontinuity();
void displayEnhancedStatus(float, float, float) {}
void formatFloatSafe(char*, size_t, float, int) {}
void resetTracking();
void resetStableOutput();
bool verifyWeightStability(float);
void performTrackingAdjustment(float);
"""


CPP_TESTS = r"""
void sample(float value, int count) {
    for (int index = 0; index < count; ++index) {
        scale.raw = value;
        lastSampleMs = clockValue;
        pureScale();
        clockValue += sampleInterval;
    }
}

void sampleWithGap(float value, unsigned long gapMs) {
    clockValue = lastSampleMs + gapMs;
    sample(value, 1);
}

void sampleFor(float value, unsigned long duration) {
    sample(value, (duration + sampleInterval - 1) / sampleInterval);
}

bool settled(float expected) {
    return std::isfinite(f_displayedValue) &&
           std::fabs(f_displayedValue - expected) < .05f &&
           std::isfinite(f_driftCompensation) &&
           std::fabs(f_driftCompensation) <= .05f;
}

bool additions(int impact) {
    sample(0, 10);
    for (int index = 1; index <= 13; ++index) {
        const float weight = index * 2.1f / 13;
        if (impact) sample(weight + .085f, 1);
        if (impact == 2) {
            for (int recovery = 1; recovery <= 10; ++recovery) {
                sample(weight + .085f - recovery * .0085f, 1);
            }
        }
        if (impact) {
            sampleFor(weight, 500);
            if (!settled(weight)) return false;
        }
        sample(weight, 20);
    }
    sample(2.1f, 100);
    return settled(2.1f);
}

bool removals() {
    sample(0, 10);
    sample(2.1f, 30);
    for (int index = 1; index <= 13; ++index) {
        const float weight = 2.1f - index * 2.1f / 13;
        sample(weight - .085f, 1);
        sample(weight, 20);
    }
    sample(0, 100);
    return settled(0);
}

bool stationaryNoise() {
    sample(0, 10);
    sample(1, 30);
    for (int index = 0; index < 600; ++index) {
        sample(1.0f + (index % 2 == 0 ? .02f : -.02f), 1);
    }
    sample(1, 100);
    return settled(1);
}

bool plateauNoise(unsigned long duration) {
    sampleFor(0, 1000);
    sampleFor(1.02f, 3000);
    const long initial = std::lround(f_displayedValue * 10);
    for (int plateau = 0; plateau < 20; ++plateau) {
        const float value = plateau % 2 == 0 ? 1.02f : 1.08f;
        for (unsigned long elapsed = 0; elapsed < duration; elapsed += sampleInterval) {
            sample(value, 1);
            if (std::lround(f_displayedValue * 10) != initial) return false;
            if (std::fabs(f_driftCompensation) > .01f) return false;
        }
    }
    return true;
}

void warmWithDrift() {
    sample(0, 10);
    sample(1, 30);
    const int count = 30000 / sampleInterval;
    for (int index = 1; index <= count; ++index) {
        sample(1.0f + index * .001f * sampleInterval / 100, 1);
    }
    sample(1.3f, 30);
}

bool resetState() {
    return f_driftCompensation == 0 && !scaleDriftState.ready &&
           f_thermalDriftCompensation == 0 && !thermalDriftState.qualified &&
           thermalDriftState.count == 0 && !thermalDriftState.hasLast &&
           f_tracking_offset == 0 && !b_tracking_active &&
           f_previous_stable_value == 0 && stableOutputCandidate == 0 &&
           stableOutputInput == 0 && stableOutputCandidateInput == 0 && !stableOutputSettling;
}

bool smallIncrements() {
    sample(0, 10);
    sample(1, 30);
    for (int index = 1; index <= 10; ++index) {
        sample(1.0f + index * .05f, 20);
        const float input = applyTrackingCompensation(scale.raw - f_driftCompensation);
        if (std::fabs(f_displayedValue - input) >
            STABLE_OUTPUT_THRESHOLD + SCALE_QUIET_THRESHOLD) return false;
    }
    return settled(1.5f);
}

bool stationaryDrift(float direction) {
    sample(0, 10);
    sample(1, 30);
    const int count = 50000 / sampleInterval;
    for (int index = 1; index <= count; ++index) {
        sample(1.0f + direction * index * .001f * sampleInterval / 100, 1);
    }
    const float finalInput = 1.0f + direction * .5f;
    sample(finalInput, 100);
    const bool enabled = f_maxDriftCompensation > 0;
    const float expected = enabled ? 1.0f : finalInput;
    const float expectedCompensation = enabled ? direction * .5f : 0.0f;
    return std::isfinite(f_displayedValue) &&
           std::fabs(f_displayedValue - expected) < .05f &&
           std::fabs(f_driftCompensation - expectedCompensation) < .05f;
}

bool zeroDrift(float direction) {
    sampleFor(0, 3000);
    const int count = 60000 / sampleInterval;
    const bool enabled = f_maxDriftCompensation > 0;
    for (int index = 1; index <= count; ++index) {
        const float input = direction * index * .001f * sampleInterval / 100;
        sample(input, 1);
        if (enabled && std::fabs(f_displayedValue) > .14f) return false;
    }
    for (unsigned long index = 0; index < 10000 / sampleInterval; ++index) {
        sample(direction * .6f, 1);
        if (enabled && std::fabs(f_displayedValue) > .14f) return false;
    }
    const float input = applyTrackingCompensation(scale.raw - f_driftCompensation);
    return enabled ? std::fabs(f_driftCompensation - direction * .6f) < .05f
                   : f_driftCompensation == 0 &&
                     std::fabs(f_displayedValue - input) <=
                       STABLE_OUTPUT_THRESHOLD + SCALE_QUIET_THRESHOLD;
}

bool hiddenLoadRescue() {
    sampleFor(0, 3000);
    for (unsigned long index = 1; index <= 30000 / sampleInterval; ++index) {
        sample(index * .001f * sampleInterval / 100, 1);
    }
    sampleFor(.3f, 3000);
    const float compensation = f_driftCompensation;
    const float expected = 1.1f - compensation;
    TRACKING_UPDATE_INTERVAL = 100000;
    f_tracking_offset = expected;
    f_tracking_target = 0;
    b_tracking_active = true;
    sample(1.1f, 1);
    bool rescued = false;
    for (unsigned long elapsed = 0; elapsed < 2200; elapsed += sampleInterval) {
        sample(1.1f, 1);
        if (std::fabs(f_driftCompensation - compensation) > .01f) return false;
        if (std::fabs(f_displayedValue - expected) < .05f) rescued = true;
    }
    return rescued;
}

bool slowLoading() {
    sampleFor(0, 1000);
    sampleFor(1, 3000);
    const bool enabled = f_maxDriftCompensation > 0;
    for (unsigned long index = 1; index <= 60000 / sampleInterval; ++index) {
        sample(1.0f + index * .001f * sampleInterval / 100, 1);
        if (enabled) {
            if (std::fabs(f_displayedValue - 1) > .05f) return false;
        } else {
            const float input = applyTrackingCompensation(scale.raw);
            if (std::fabs(f_displayedValue - input) >
                STABLE_OUTPUT_THRESHOLD + SCALE_QUIET_THRESHOLD) return false;
        }
    }
    return enabled ? f_driftCompensation > .55f
                   : f_driftCompensation == 0 && f_displayedValue > 1.45f;
}

bool freshSettlingCandidate() {
    applyStableOutput(1.0f, 1.0f);
    clockValue += 500;
    applyStableOutput(1.0f, 1.0f);
    if (stableOutputSettling) return false;
    clockValue += 500;
    applyStableOutput(1.009f, 1.1f);
    if (!stableOutputSettling || stableOutputCandidateSince != clockValue ||
        std::fabs(stableOutputCandidate - 1.009f) > .00001f) return false;
    clockValue += 100;
    applyStableOutput(1.009f, 1.1f);
    return stableOutputSettling;
}

bool completedTare() {
    warmWithDrift();
    scale.tareDone = true;
    sample(0, 1);
    if (!resetState() || f_displayedValue != 0) return false;
    sample(0, 30);
    if (!settled(0)) return false;
    sample(2.1f, 30);
    return settled(2.1f);
}

bool switchedMode() {
    const float selected = f_maxDriftCompensation;
    setMaxDriftCompensation(.075f);
    warmWithDrift();
    if (f_driftCompensation < .2f) return false;
    setMaxDriftCompensation(0);
    if (!resetState() || scale.raw != 1.3f) return false;
    sample(1.3f, 30);
    if (!settled(1.3f)) return false;
    setMaxDriftCompensation(selected);
    if (!resetState() || scale.raw != 1.3f) return false;
    sample(1.3f, 30);
    return settled(1.3f);
}

bool adcDiscontinuity() {
    warmWithDrift();
    resetScaleOutputAfterAdcDiscontinuity();
    if (!resetState() || f_displayedValue != 0) return false;
    sample(1.3f, 30);
    return settled(1.3f);
}

void freshScaleForSdc() {
    setMaxDriftCompensation(0.05f);
    setSdcBetaEnabled(true);
}

void driftFor(float base, float rate, int count) {
    for (int index = 1; index <= count; ++index) {
        sample(base + rate * (float)index * 0.1f, 1);
    }
}

bool sdcDrift(float direction) {
    sample(0, 10);
    sample(100, 30);
    const float rate = direction * 0.03f;
    bool activeSeen = false;
    float microAtActive = 0.0f;
    for (int index = 1; index <= 400; ++index) {
        sample(100.0f + rate * (float)index * 0.1f, 1);
        if (thermalDriftActive()) {
            if (!activeSeen) {
                activeSeen = true;
                microAtActive = f_driftCompensation;
            } else if (f_driftCompensation != microAtActive) {
                return false;
            }
        }
        if (std::fabs(f_presentedValue - f_displayedValue) > 0.41f) return false;
    }
    for (int index = 0; index < 100; ++index) {
        sample(100.0f + rate * 40.0f, 1);
        if (thermalDriftActive() && f_driftCompensation != microAtActive) return false;
    }
    const float comp = f_thermalDriftCompensation;
    const bool signOk = direction > 0 ? comp > 0.3f : comp < -0.3f;
    return activeSeen && signOk && std::fabs(comp) < 2.5f &&
           std::fabs(f_displayedValue - 100.0f) < 0.35f &&
           std::fabs(f_presentedValue - f_displayedValue) <= 0.41f;
}

bool sdcRemovalReversal() {
    sample(0, 10);
    sample(100, 30);
    driftFor(100.0f, 0.03f, 300);
    if (f_thermalDriftCompensation < 0.2f) return false;
    sample(0, 1);
    if (f_thermalDriftCompensation != 0 || thermalDriftState.qualified) return false;
    sample(0, 20);
    driftFor(0.0f, -0.03f, 300);
    sample(-0.9f, 100);
    return f_thermalDriftCompensation < -0.2f &&
           std::fabs(f_driftCompensation) < 0.5f &&
           std::fabs(f_displayedValue) < 0.5f;
}

bool sdcStepLarge() {
    sample(0, 10);
    sample(100, 30);
    driftFor(100.0f, 0.03f, 300);
    if (f_thermalDriftCompensation < 0.2f) return false;
    const float before = scale.raw;
    sample(before + 5.0f, 1);
    if (f_thermalDriftCompensation != 0 || thermalDriftState.qualified) return false;
    sample(before + 5.0f, 300);
    return f_thermalDriftCompensation == 0 && !thermalDriftState.qualified;
}

bool sdcStepSmall() {
    sample(0, 10);
    sample(100, 30);
    sample(100.6f, 1);
    sample(100.6f, 300);
    return f_thermalDriftCompensation == 0 && !thermalDriftState.qualified &&
           std::fabs(f_displayedValue - 100.6f) < 0.3f;
}

bool sdcSoftJump() {
    sample(0, 10);
    sample(100, 30);
    driftFor(100.0f, 0.03f, 300);
    if (f_thermalDriftCompensation < 0.2f) return false;
    const float raw = scale.raw;
    sample(raw + 0.6f, 1);
    sample(raw + 1.2f, 1);
    return f_thermalDriftCompensation == 0 && !thermalDriftState.qualified;
}

bool sdcPourFast() {
    sample(0, 10);
    sample(100, 30);
    bool neverQualified = true;
    for (int index = 1; index <= 100; ++index) {
        sample(100.0f + 0.2f * (float)index, 1);
        if (thermalDriftState.qualified || f_thermalDriftCompensation != 0) neverQualified = false;
    }
    sample(120.0f, 50);
    return neverQualified && f_thermalDriftCompensation == 0 &&
           std::fabs(f_displayedValue - 120.0f) < 0.3f;
}

bool sdcSlowBoundary() {
    sample(0, 10);
    sample(100, 30);
    driftFor(100.0f, 0.003f, 400);
    if (f_thermalDriftCompensation != 0 || thermalDriftState.qualified) return false;

    freshScaleForSdc();
    sample(0, 10);
    sample(100, 30);
    driftFor(100.0f, 0.005f, 400);
    if (!(f_thermalDriftCompensation > 0.02f)) return false;

    freshScaleForSdc();
    sample(0, 10);
    sample(100, 30);
    bool neverQualified = true;
    for (int index = 1; index <= 200; ++index) {
        sample(100.0f + 0.16f * (float)index * 0.1f, 1);
        if (thermalDriftState.qualified || f_thermalDriftCompensation != 0) neverQualified = false;
    }
    return neverQualified;
}

bool sdcFastRamp(float direction) {
    sample(0, 10);
    sample(100, 30);
    bool neverQualified = true;
    const float rate = direction * 0.16f;
    for (int index = 1; index <= 200; ++index) {
        sample(100.0f + rate * (float)index * 0.1f, 1);
        if (thermalDriftState.qualified || f_thermalDriftCompensation != 0) neverQualified = false;
    }
    if (!neverQualified || thermalDriftState.qualified || f_thermalDriftCompensation != 0) return false;
    sample(100.0f + rate * 20.0f, 100);
    return !thermalDriftState.qualified && f_thermalDriftCompensation == 0;
}

bool sdcFastRampAfterQualified(float direction) {
    sample(0, 10);
    sample(100, 30);
    driftFor(100.0f, direction * 0.03f, 300);
    if (direction * f_thermalDriftCompensation < 0.2f) return false;
    const float before = f_thermalDriftCompensation;
    const float startRaw = scale.raw;
    bool vetoSeen = false;
    float vetoComp = 0.0f;
    for (int index = 1; index <= 100; ++index) {
        sample(startRaw + direction * 0.16f * (float)index * 0.1f, 1);
        if (thermalDriftState.count <= 21 && !thermalDriftState.qualified) {
            if (thermalDriftState.candCount != 0 || thermalDriftState.rate != 0.0f) return false;
            if (!vetoSeen) {
                vetoSeen = true;
                vetoComp = f_thermalDriftCompensation;
                // Only the pre-veto ramp tail may integrate the old qualified rate.
                if (std::fabs(vetoComp - before) > 0.12f) return false;
            } else if (f_thermalDriftCompensation != vetoComp) {
                return false;
            }
        }
    }
    if (!vetoSeen || f_thermalDriftCompensation != vetoComp) return false;
    sample(startRaw + direction * 1.6f, 100);
    return !thermalDriftState.qualified && f_thermalDriftCompensation == vetoComp;
}

bool sdcMaxCompClamp() {
    sample(0, 10);
    sample(100, 30);
    driftFor(100.0f, 0.1f, 2000);
    return thermalDriftState.qualified &&
           std::fabs(f_thermalDriftCompensation - 15.0f) < 0.01f;
}

bool sdcGapBoundary() {
    sample(0, 10);
    sample(100, 30);
    driftFor(100.0f, 0.03f, 300);
    if (f_thermalDriftCompensation < 0.2f) return false;
    const float before = f_thermalDriftCompensation;
    sampleWithGap(scale.raw, 600);
    if (f_thermalDriftCompensation <= before || !thermalDriftState.qualified) return false;
    sampleWithGap(scale.raw, 601);
    return f_thermalDriftCompensation == 0 && !thermalDriftState.qualified &&
           thermalDriftState.count == 1 && thermalDriftState.hasLast;
}

bool sdcInvalidReset() {
    sample(0, 10);
    sample(100, 30);
    driftFor(100.0f, 0.03f, 300);
    if (f_thermalDriftCompensation < 0.2f) return false;
    invalidReading = true;
    sample(scale.raw, 1);
    invalidReading = false;
    return f_thermalDriftCompensation == 0 && !thermalDriftState.qualified &&
           thermalDriftState.count == 0 && !thermalDriftState.hasLast;
}

bool sdcMasterOff() {
    sample(0, 10);
    sample(100, 30);
    driftFor(100.0f, 0.03f, 300);
    return f_thermalDriftCompensation == 0 && !thermalDriftState.qualified &&
           thermalDriftState.count == 0 &&
           f_displayedValue > 100.5f;
}

bool sdcToggleOff() {
    sample(0, 10);
    sample(100, 30);
    driftFor(100.0f, 0.03f, 300);
    if (f_thermalDriftCompensation < 0.2f) return false;
    setSdcBetaEnabled(false);
    if (f_thermalDriftCompensation != 0 || thermalDriftState.qualified) return false;
    sample(scale.raw + 0.003f, 50);
    return f_thermalDriftCompensation == 0 && thermalDriftState.count == 0 &&
           f_presentedValue == f_displayedValue;
}

bool sdcTareReset() {
    sample(0, 10);
    sample(100, 30);
    driftFor(100.0f, 0.03f, 300);
    if (f_thermalDriftCompensation < 0.2f) return false;
    scale.tareDone = true;
    sample(scale.raw, 1);
    if (!resetState() || f_displayedValue != 0 || f_presentedValue != 0) return false;
    sample(0, 30);
    if (!settled(0)) return false;
    sample(2.1f, 30);
    return settled(2.1f);
}

bool sdcModeChange() {
    sample(0, 10);
    sample(100, 30);
    driftFor(100.0f, 0.03f, 300);
    const float before = f_thermalDriftCompensation;
    if (before < 0.2f) return false;
    b_extraction = true;
    b_mode = 1;
    sample(scale.raw, 20);
    if (f_thermalDriftCompensation < before * 0.5f) return false;
    if (f_presentedValue != f_displayedValue) return false;
    b_extraction = false;
    b_mode = 0;
    sample(scale.raw, 20);
    if (f_thermalDriftCompensation < before * 0.5f) return false;
    if (f_presentedValue != f_displayedValue) return false;
    return true;
}

bool sdcPresentation() {
    DisplayContinuityState st = {};
    unsigned long at = 0;
    float out = displayContinuityUpdate(st, 100.0f, 100.0f, at += 100, true, false);
    if (std::fabs(out - 100.0f) > 1e-4f) return false;
    int last = std::lround(out * 10.0f);
    int flips = 0;
    const float seq[] = {100.1f, 100.0f, 100.2f, 100.1f, 100.0f,
                         100.1f, 100.0f, 100.2f, 100.1f, 100.0f};
    for (float target : seq) {
        out = displayContinuityUpdate(st, target, target, at += 100, true, false);
        const int q = std::lround(out * 10.0f);
        if (q != last) { ++flips; last = q; }
    }
    if (flips != 0) return false;
    out = displayContinuityUpdate(st, 100.5f, 100.5f, at += 100, true, false);
    if (std::fabs(out - 100.5f) > 1e-4f) return false;
    out = displayContinuityUpdate(st, 100.6f, 100.6f, at += 700, true, false);
    if (std::fabs(out - 100.6f) > 1e-4f) return false;
    out = displayContinuityUpdate(st, 101.0f, 101.0f, at += 100, true, true);
    if (std::fabs(out - 101.0f) > 1e-4f) return false;
    out = displayContinuityUpdate(st, 103.0f, 103.0f, at += 100, true, false);
    return std::fabs(out - 103.0f) < 1e-4f || std::fabs(out - 103.0f) <= DisplayContinuityMaxErrorG + 1e-4f;
}

bool sdcOffLegacy() {
    sample(0, 10);
    sample(100, 30);
    for (int index = 1; index <= 300; ++index) {
        sample(100.0f + 0.003f * (float)index, 1);
        if (f_thermalDriftCompensation != 0 || thermalDriftState.qualified ||
            thermalDriftState.count != 0) return false;
        if (f_presentedValue != f_displayedValue) return false;
    }
    return true;
}

int main(int, char** argv) {
    const std::string scenario = argv[2];
    sampleInterval = std::strtoul(argv[3], nullptr, 10);
    setMaxDriftCompensation(std::strtof(argv[1], nullptr));
    const bool sdcEnabled = scenario != "sdc-off-legacy" && scenario.rfind("sdc-", 0) == 0;
    setSdcBetaEnabled(sdcEnabled);
    const bool passed = scenario == "additions" ? additions(0) :
                        scenario == "impacts" ? additions(1) :
                        scenario == "tails" ? additions(2) :
                        scenario == "removals" ? removals() :
                        scenario == "small" ? smallIncrements() :
                        scenario == "noise" ? stationaryNoise() :
                        scenario == "plateaus-500" ? plateauNoise(500) :
                        scenario == "plateaus-800" ? plateauNoise(800) :
                        scenario == "plateaus-1000" ? plateauNoise(1000) :
                        scenario == "tare" ? completedTare() :
                        scenario == "mode" ? switchedMode() :
                        scenario == "adc" ? adcDiscontinuity() :
                        scenario == "drift-positive" ? stationaryDrift(1) :
                        scenario == "drift-negative" ? stationaryDrift(-1) :
                        scenario == "zero-positive" ? zeroDrift(1) :
                        scenario == "zero-negative" ? zeroDrift(-1) :
                        scenario == "rescue" ? hiddenLoadRescue() :
                        scenario == "slow-load" ? slowLoading() :
                        scenario == "settling-age" ? freshSettlingCandidate() :
                        scenario == "sdc-drift-positive" ? sdcDrift(1) :
                        scenario == "sdc-drift-negative" ? sdcDrift(-1) :
                        scenario == "sdc-removal-reversal" ? sdcRemovalReversal() :
                        scenario == "sdc-step-large" ? sdcStepLarge() :
                        scenario == "sdc-step-small" ? sdcStepSmall() :
                        scenario == "sdc-soft-jump" ? sdcSoftJump() :
                        scenario == "sdc-pour-fast" ? sdcPourFast() :
                        scenario == "sdc-fast-ramp-positive" ? sdcFastRamp(1) :
                        scenario == "sdc-fast-ramp-negative" ? sdcFastRamp(-1) :
                        scenario == "sdc-fast-ramp-qualified-positive" ? sdcFastRampAfterQualified(1) :
                        scenario == "sdc-fast-ramp-qualified-negative" ? sdcFastRampAfterQualified(-1) :
                        scenario == "sdc-slow-boundary" ? sdcSlowBoundary() :
                        scenario == "sdc-maxcomp-clamp" ? sdcMaxCompClamp() :
                        scenario == "sdc-gap" ? sdcGapBoundary() :
                        scenario == "sdc-invalid" ? sdcInvalidReset() :
                        scenario == "sdc-master-off" ? sdcMasterOff() :
                        scenario == "sdc-toggle-off" ? sdcToggleOff() :
                        scenario == "sdc-tare-reset" ? sdcTareReset() :
                        scenario == "sdc-mode-change" ? sdcModeChange() :
                        scenario == "sdc-presentation" ? sdcPresentation() :
                        scenario == "sdc-off-legacy" ? sdcOffLegacy() : false;
    std::cout << (passed ? "PASS" : "FAIL") << std::fixed << std::setprecision(6)
              << " threshold=" << f_maxDriftCompensation << " scenario=" << scenario
              << " interval=" << sampleInterval
              << " input=" << scale.raw << " displayed=" << f_displayedValue
              << " presented=" << f_presentedValue
              << " compensation=" << f_driftCompensation
              << " slope=" << f_thermalDriftCompensation
              << " tracking=" << f_tracking_offset << std::endl;
    return passed ? 0 : 1;
}
"""


def sourceSection(text, start, end):
    first = text.index(start)
    last = text.index(end, first)
    return text[first:last]


def replaySource(tests=CPP_TESTS, beforePipeline=""):
    sketch = (ROOT / "src" / "hds.ino").read_text(encoding="utf-8")
    parameter = (ROOT / "include" / "parameter.h").read_text(encoding="utf-8")
    state = sourceSection(parameter, "struct ScaleSignalState", "static inline void rejectScaleSignal()")
    state += sourceSection(parameter, "static float f_tracking_offset",
                           "static uint8_t g_resetReasonCode")
    pipeline = sourceSection(sketch, "void updateAdaptiveTracking(float current_weight)",
                             "float getTemperatureDriftCompensation()")
    resets = sourceSection(sketch, "void resetTracking() {",
                           "bool wakeScaleFromSoftSleep(")
    adcReset = sourceSection(sketch, "void resetScaleOutputAfterAdcDiscontinuity() {",
                             "void holdScaleOutputAtZero() {")
    return "\n".join((CPP_PREFIX, state, '#include "scale_drift.h"',
                      beforePipeline, pipeline, resets, adcReset, tests))


def main():
    compiler = shutil.which("g++") or shutil.which("clang++")
    if compiler is None:
        raise RuntimeError("g++ or clang++ is required for the scale drift check")
    with tempfile.TemporaryDirectory(prefix="hds-scale-drift-") as temporary:
        executable = Path(temporary) / ("scale-drift.exe" if os.name == "nt" else "scale-drift")
        subprocess.run(
            [compiler, "-std=c++17", "-O0", "-Wall", "-Wextra", "-x", "c++", "-",
             "-I", str(ROOT / "include"), "-o", str(executable)],
            input=replaySource(), text=True, check=True,
        )
        failures = []
        for interval, scenarios in ((100, SCENARIOS), (20, FAST_SCENARIOS)):
            for scenario in scenarios:
                for threshold in THRESHOLDS:
                    result = subprocess.run(
                        [str(executable), threshold, scenario, str(interval)],
                        capture_output=True, text=True,
                    )
                    print(result.stdout, end="", flush=True)
                    if result.stderr:
                        print(result.stderr, end="", flush=True)
                    if result.returncode:
                        failures.append(f"{scenario}@{threshold}/{interval}ms")
        for scenario in SDC_SCENARIOS:
            threshold = "0" if scenario == "sdc-master-off" else "0.05"
            result = subprocess.run(
                [str(executable), threshold, scenario, "100"],
                capture_output=True, text=True,
            )
            print(result.stdout, end="", flush=True)
            if result.stderr:
                print(result.stderr, end="", flush=True)
            if result.returncode:
                failures.append(f"{scenario}@{threshold}/100ms")
        if failures:
            raise AssertionError("scale drift checks failed: " + ", ".join(failures))
    print("scale drift compensation checks passed")


if __name__ == "__main__":
    main()
