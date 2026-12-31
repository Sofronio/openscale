#ifndef DISPLAY_CONTINUITY_H
#define DISPLAY_CONTINUITY_H

#include <math.h>

static const float DisplayContinuityDeadbandG = 0.20f;
static const float DisplayContinuityBudgetG = 0.40f;
static const float DisplayContinuitySlewGps = 0.30f;
static const float DisplayContinuityBudgetSlewGps = 0.60f;
static const float DisplayContinuityStepBypassG = 0.40f;
static const float DisplayContinuityFastDeltaG = 0.09f;
static const float DisplayContinuityZeroSnapG = 0.14f;
static const float DisplayContinuityStaleG = 0.02f;
static const float DisplayContinuityStaleRefG = 0.05f;
static const float DisplayContinuityMaxErrorG = DisplayContinuityBudgetG;
static const unsigned long DisplayContinuityMaxHoldMs = 5000;
static const unsigned long DisplayContinuityMaxRecoveryMs = 5800;
static const unsigned long DisplayContinuityGraceMs = 1500;
static const unsigned long DisplayContinuitySettleMs = 20000;
static const unsigned long DisplayContinuityGapMs = 600;

struct DisplayContinuityState {
  bool init;
  float shown;
  float lastTarget;
  float lastDelta;
  unsigned fastRun;
  float prevDelta;
  unsigned long lastMs;
  unsigned long lastEvidenceMs;
  unsigned long holdSinceMs;
  float staleRefTarget;
  unsigned long lastRealMoveMs;
  bool hasRealMove;
  bool hasEvidence;
  bool aboveStale;
};

static inline float displayContinuityZeroSnap(float v, float target) {
  return (target == 0.0f && v >= -DisplayContinuityZeroSnapG && v <= DisplayContinuityZeroSnapG) ? 0.0f : v;
}

static inline void displayContinuityReset(DisplayContinuityState &st, float value) {
  st = {};
  st.init = true;
  st.shown = value;
  st.aboveStale = false;
}

static inline float displayContinuityUpdate(DisplayContinuityState &st,
    float target, float raw, unsigned long nowMs,
    bool tdsEvidence, bool forceBypass) {
  (void)raw;
  if (!st.init) {
    displayContinuityReset(st, target);
    st.lastTarget = target;
    st.lastMs = nowMs;
    st.lastDelta = 0.0f;
    st.prevDelta = 0.0f;
    st.lastEvidenceMs = nowMs;
    st.hasEvidence = tdsEvidence;
    st.holdSinceMs = nowMs;
    return displayContinuityZeroSnap(target, target);
  }

  const unsigned long dtMs = nowMs - st.lastMs;
  const float d = target - st.lastTarget;
  const float priorDelta = st.lastDelta;
  const float prevPrevDelta = st.prevDelta;
  const bool eventReset = forceBypass ||
      (dtMs > DisplayContinuityGapMs);
  const bool oppositeBefore = (fabsf(prevPrevDelta) > DisplayContinuityFastDeltaG) &&
                              (prevPrevDelta * d < 0.0f);
  const bool fastDir = (fabsf(d) > DisplayContinuityFastDeltaG) &&
                       (fabsf(priorDelta) > DisplayContinuityFastDeltaG) &&
                       (d * priorDelta > 0.0f) &&
                       (!oppositeBefore || fabsf(d) > 0.15f);
  const bool stepBypass = fabsf(d) >= DisplayContinuityStepBypassG;

  st.lastTarget = target;
  st.lastMs = nowMs;
  st.prevDelta = priorDelta;
  st.lastDelta = d;

  if (eventReset) {
    st.shown = target;
    st.fastRun = 0;
    st.hasEvidence = false;
    st.lastEvidenceMs = nowMs;
    st.holdSinceMs = nowMs;
    st.aboveStale = false;
    st.hasRealMove = false;
    st.lastRealMoveMs = nowMs;
    return displayContinuityZeroSnap(target, target);
  }

  st.fastRun = fastDir ? st.fastRun + 1 : 0;
  if (stepBypass || fastDir) {
    st.hasRealMove = true;
    st.lastRealMoveMs = nowMs;
  }
  if (stepBypass) {
    st.shown = target;
    st.holdSinceMs = nowMs;
    st.aboveStale = false;
    return displayContinuityZeroSnap(target, target);
  }
  if (fastDir) {
    st.shown += d;
  }
  const bool quietSettling = st.hasRealMove &&
      (unsigned long)(nowMs - st.lastRealMoveMs) <= DisplayContinuitySettleMs;
  if (tdsEvidence) {
    st.lastEvidenceMs = nowMs;
    st.hasEvidence = true;
  }
  const bool graceActive = st.hasEvidence &&
      (unsigned long)(nowMs - st.lastEvidenceMs) <= DisplayContinuityGraceMs;
  const bool active = tdsEvidence || graceActive || quietSettling;

  if (!active) {
    st.shown = target;
    st.holdSinceMs = nowMs;
    st.aboveStale = false;
    return displayContinuityZeroSnap(target, target);
  }

  const float dt = (float)dtMs * 0.001f;
  if (fastDir) {
    const float ef = target - st.shown;
    const float absEf = fabsf(ef);
    if (st.fastRun >= 4) {
      float step = DisplayContinuitySlewGps * dt;
      if (step >= absEf) st.shown = target;
      else st.shown += (ef > 0.0f ? step : -step);
    }
    if (st.shown > target + DisplayContinuityMaxErrorG) st.shown = target + DisplayContinuityMaxErrorG;
    else if (st.shown < target - DisplayContinuityMaxErrorG) st.shown = target - DisplayContinuityMaxErrorG;
    st.holdSinceMs = nowMs;
    st.aboveStale = false;
    return displayContinuityZeroSnap(st.shown, target);
  }

  const float e = target - st.shown;
  const float absE = fabsf(e);

  if (absE > DisplayContinuityBudgetG) {
    float step = DisplayContinuityBudgetSlewGps * dt;
    if (step >= absE) {
      st.shown = target;
    } else {
      st.shown += (e > 0.0f ? step : -step);
    }
    if (st.shown > target + DisplayContinuityMaxErrorG) st.shown = target + DisplayContinuityMaxErrorG;
    else if (st.shown < target - DisplayContinuityMaxErrorG) st.shown = target - DisplayContinuityMaxErrorG;
    st.holdSinceMs = nowMs;
    st.aboveStale = false;
  } else {
    if (absE <= DisplayContinuityStaleG) {
      st.aboveStale = false;
      st.holdSinceMs = nowMs;
    } else {
      if (!st.aboveStale) {
        st.aboveStale = true;
        st.holdSinceMs = nowMs;
        st.staleRefTarget = target;
      } else if (fabsf(target - st.staleRefTarget) > DisplayContinuityStaleRefG) {
        st.staleRefTarget = target;
        st.holdSinceMs = nowMs;
      }
    }
    const bool stale = st.aboveStale &&
        (unsigned long)(nowMs - st.holdSinceMs) >= DisplayContinuityMaxHoldMs;
    const float deadband = (target == 0.0f || stale) ? 0.0f
                                                     : DisplayContinuityDeadbandG;
    if (absE > deadband) {
      float step = DisplayContinuitySlewGps * dt;
      if (step >= absE) {
        st.shown = target;
      } else {
        st.shown += (e > 0.0f ? step : -step);
      }
      if (fabsf(target - st.shown) <= DisplayContinuityStaleG) {
        st.aboveStale = false;
        st.holdSinceMs = nowMs;
      }
    }
  }
  return displayContinuityZeroSnap(st.shown, target);
}

#endif
