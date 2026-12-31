#ifndef HDS_THERMAL_DRIFT_H
#define HDS_THERMAL_DRIFT_H

#include <math.h>

struct ThermalDriftFit {
  int n;
  float slope;
  float rms;
  float se;
  float maxRes;
  float outLim;
  float rmsLim;
  float sigLim;
  bool ok;
};

inline bool thermalDriftActive() {
  return thermalDriftState.qualified || f_thermalDriftCompensation != 0.0f;
}

inline void resetThermalDriftCompensation() {
  f_thermalDriftCompensation = 0.0f;
  thermalDriftState = {};
}

static inline int thermalDriftBufPos(int i) {
  return (thermalDriftState.head + i) % ThermalDriftBufCap;
}

static bool thermalDriftFitAt(unsigned long now, unsigned long windowMs, int minSamples,
                              int samplesInUse, ThermalDriftFit *out) {
  ThermalDriftState &st = thermalDriftState;
  const int n = st.count;
  int first = 0;
  while (first < n && (now - st.bufT[thermalDriftBufPos(first)]) > windowMs) first++;
  const int m = n - first;
  if (m < minSamples) return false;
  const unsigned long t0 = st.bufT[thermalDriftBufPos(first)];

  float sx = 0.0f, sy = 0.0f;
  for (int i = first; i < n; i++) {
    const int p = thermalDriftBufPos(i);
    sx += (float)(unsigned long)(st.bufT[p] - t0) * 0.001f;
    sy += st.bufY[p];
  }
  const float mx = sx / (float)m;
  const float my = sy / (float)m;
  float sxx = 0.0f, sxy = 0.0f;
  for (int i = first; i < n; i++) {
    const int p = thermalDriftBufPos(i);
    const float dx = (float)(unsigned long)(st.bufT[p] - t0) * 0.001f - mx;
    sxx += dx * dx;
    sxy += dx * (st.bufY[p] - my);
  }
  if (sxx <= 0.0f) return false;
  const float slope = sxy / sxx;

  float ss = 0.0f, maxRes = 0.0f;
  for (int i = first; i < n; i++) {
    const int p = thermalDriftBufPos(i);
    const float x = (float)(unsigned long)(st.bufT[p] - t0) * 0.001f;
    const float res = (st.bufY[p] - my) - slope * (x - mx);
    ss += res * res;
    if (fabsf(res) > maxRes) maxRes = fabsf(res);
  }
  const float rms = sqrtf(ss / (float)m);

  float sumD = 0.0f;
  for (int i = first + 1; i < n; i++) {
    sumD += st.bufY[thermalDriftBufPos(i)] - st.bufY[thermalDriftBufPos(i - 1)];
  }
  const float md = sumD / (float)(m - 1);
  float ssD = 0.0f;
  for (int i = first + 1; i < n; i++) {
    const float d = (st.bufY[thermalDriftBufPos(i)] - st.bufY[thermalDriftBufPos(i - 1)]) - md;
    ssD += d * d;
  }
  const float sdd = sqrtf(ssD / (float)(m - 1));
  const float sCount = samplesInUse > 0 ? (float)samplesInUse : 1.0f;
  const float sigmaFloor = sdd * sqrtf(sCount * 0.5f);
  const float sigmaRef = rms > sigmaFloor ? rms : sigmaFloor;
  const float se = (sigmaRef / sqrtf(sxx)) * sqrtf(sCount);

  const float absSlope = fabsf(slope);
  float rmsBase = ThermalDriftRmsNoiseMult * sigmaFloor;
  if (rmsBase < ThermalDriftMaxRms) rmsBase = ThermalDriftMaxRms;
  const float rmsLim = rmsBase * (st.qualified ? ThermalDriftKeepRmsMult : 1.0f);
  const float sigLim = (st.qualified ? ThermalDriftKeepSignK : ThermalDriftSignK) * se;
  float outLim = ThermalDriftOutlierRmsMult * rms;
  if (outLim < ThermalDriftOutlierG) outLim = ThermalDriftOutlierG;
  if (st.qualified) outLim *= ThermalDriftKeepOutlierMult;

  out->n = m;
  out->slope = slope;
  out->rms = rms;
  out->se = se;
  out->maxRes = maxRes;
  out->outLim = outLim;
  out->rmsLim = rmsLim;
  out->sigLim = sigLim;
  out->ok = (rms <= rmsLim) && (absSlope >= ThermalDriftMinRate) &&
            (absSlope <= ThermalDriftMaxRate) && (maxRes <= outLim) &&
            (absSlope >= sigLim);
  return true;
}

static void thermalDriftEvaluate(unsigned long now, int samplesInUse) {
  ThermalDriftState &st = thermalDriftState;
  ThermalDriftFit fs = {}, fl = {};
  const bool hs = thermalDriftFitAt(now, (unsigned long)ThermalDriftWindowMs,
                                    ThermalDriftMinSamples, samplesInUse, &fs);
  const bool hl = thermalDriftFitAt(now, (unsigned long)ThermalDriftSlowWindowMs,
                                    ThermalDriftSlowMinSamples, samplesInUse, &fl);
  const bool okS = hs && fs.ok;
  const bool okL = hl && fl.ok;
  bool consistent = false;
  if (hs && hl) {
    consistent = (fs.slope * fl.slope > 0.0f) &&
                 (fabsf(fs.slope) >= ThermalDriftSlowConsistFrac * fabsf(fl.slope));
  }

  const ThermalDriftFit *cand = nullptr;
  bool candSlow = false;
  if (st.qualified) {
    if (st.qualSlow) {
      if (okL) { cand = &fl; candSlow = true; }
      else if (okS) { cand = &fs; candSlow = false; }
    } else {
      if (okS) { cand = &fs; candSlow = false; }
      else if (okL && consistent) { cand = &fl; candSlow = true; }
    }
  } else {
    if (okS) { cand = &fs; candSlow = false; }
    else if (okL && consistent) { cand = &fl; candSlow = true; }
  }
  const ThermalDriftFit *ref = cand ? cand : (hs ? &fs : (hl ? &fl : nullptr));

  bool ok = cand != nullptr;
  const float slope = ok ? cand->slope : 0.0f;
  const int8_t sgn = slope > 0.0f ? 1 : (slope < 0.0f ? -1 : 0);
  if (ok && st.qualified && sgn != (st.rate > 0.0f ? 1 : -1)) {
    st.qualified = false;
    st.qualSlow = false;
    st.rate = 0.0f;
    st.candSign = 0;
    st.candCount = 0;
    ok = false;
    if (b_weight_in_serial) {
      Serial.print("TEMP-SLOPE-COMP: unqual (sign flip) r=");
      Serial.print(slope, 4);
      Serial.print("g/s comp=");
      Serial.println(f_thermalDriftCompensation, 3);
    }
  }
  if (ok) {
    if (st.candSign == sgn) {
      if (st.candCount < 255) st.candCount++;
    } else {
      st.candSign = sgn;
      st.candCount = 1;
    }
    if (st.candCount >= ThermalDriftConfirmWindows) {
      if (st.qualified) {
        st.rate = ThermalDriftEmaAlpha * slope + (1.0f - ThermalDriftEmaAlpha) * st.rate;
      } else {
        st.rate = slope;
        st.qualified = true;
        st.qualSlow = candSlow;
      }
      if (b_weight_in_serial) {
        Serial.print("TEMP-SLOPE-COMP: r=");
        Serial.print(st.rate, 4);
        Serial.print("g/s comp=");
        Serial.print(f_thermalDriftCompensation, 3);
        Serial.print("g (win ");
        Serial.print(candSlow ? "L" : "S");
        Serial.print(" r=");
        Serial.print(slope, 4);
        Serial.print(" rms=");
        Serial.print(cand->rms, 4);
        Serial.print(" se=");
        Serial.print(cand->se, 4);
        Serial.println(")");
      }
    }
  } else {
    st.candSign = 0;
    st.candCount = 0;
    if (st.qualified) {
      st.qualified = false;
      st.qualSlow = false;
      st.rate = 0.0f;
      if (b_weight_in_serial) {
        Serial.print("TEMP-SLOPE-COMP: unqual r=");
        Serial.print(ref ? ref->slope : 0.0f, 4);
        Serial.print("g/s rms=");
        Serial.print(ref ? ref->rms : 0.0f, 4);
        Serial.print(" comp=");
        Serial.println(f_thermalDriftCompensation, 3);
      }
    }
  }
}

inline void updateThermalDriftCompensation(float rawWeight, int samplesInUse,
                                           bool allow = true) {
  const unsigned long now = millis();
  ThermalDriftState &st = thermalDriftState;

  if (f_maxDriftCompensation <= 0.0f || !b_sdcBetaEnabled) {
    if (f_thermalDriftCompensation != 0.0f || st.qualified || st.qualSlow ||
        st.rate != 0.0f || st.candSign != 0 || st.candCount != 0 ||
        st.count != 0 || st.hasLast || st.evalInit || st.fastRampBlocked) {
      resetThermalDriftCompensation();
    }
    return;
  }
  if (!allow) {
    st.lastSampleMs = now;
    st.lastRaw = rawWeight;
    st.lastDelta = 0.0f;
    st.hasLast = true;
    return;
  }

  float d = 0.0f;
  unsigned long dtMs = 0;
  if (st.hasLast) {
    dtMs = now - st.lastSampleMs;
    d = rawWeight - st.lastRaw;
    const bool jumpBig = fabsf(d) > ThermalDriftJumpG;
    const bool softJump = (fabsf(d) > ThermalDriftSoftJumpG) &&
                          (fabsf(st.lastDelta) > ThermalDriftSoftJumpG) &&
                          (d * st.lastDelta > 0.0f);
    if (dtMs > (unsigned long)ThermalDriftMaxGapMs || jumpBig || softJump) {
      if (b_weight_in_serial && (f_thermalDriftCompensation != 0.0f || st.qualified)) {
        Serial.print("TEMP-SLOPE-COMP: reset (");
        Serial.print(dtMs > (unsigned long)ThermalDriftMaxGapMs ? "gap"
                     : (jumpBig ? "jump" : "softjump"));
        Serial.print(") comp=");
        Serial.print(f_thermalDriftCompensation, 3);
        Serial.println("g -> 0");
      }
      resetThermalDriftCompensation();
    }
  }
  st.lastDelta = d;
  st.lastSampleMs = now;
  st.lastRaw = rawWeight;
  st.hasLast = true;

  if (st.count >= ThermalDriftBufCap) {
    st.head = (uint8_t)((st.head + 1) % ThermalDriftBufCap);
    st.count--;
  }
  const int tail = (st.head + st.count) % ThermalDriftBufCap;
  st.bufT[tail] = now;
  st.bufY[tail] = rawWeight;
  st.count++;
  while (st.count > 0 &&
         (now - st.bufT[st.head]) > (unsigned long)ThermalDriftSlowWindowMs) {
    st.head = (uint8_t)((st.head + 1) % ThermalDriftBufCap);
    st.count--;
  }

  ThermalDriftFit recent = {};
  const bool recentOk = thermalDriftFitAt(
      now, (unsigned long)ThermalDriftRecentWindowMs, ThermalDriftRecentMinSamples,
      samplesInUse, &recent);
  // fit.ok rejects |slope| > ThermalDriftMaxRate, so check a clean fit explicitly.
  const bool fastRampVeto = recentOk && fabsf(recent.slope) > ThermalDriftMaxRate &&
      recent.rms <= recent.rmsLim && recent.maxRes <= recent.outLim &&
      fabsf(recent.slope) >= recent.sigLim;
  if (fastRampVeto) {
    st.fastRampBlocked = true;
    st.lastFastRampMs = now;
    st.qualified = false;
    st.qualSlow = false;
    st.rate = 0.0f;
    st.candSign = 0;
    st.candCount = 0;
    while (st.count > 0 &&
           (now - st.bufT[st.head]) > (unsigned long)ThermalDriftRecentWindowMs) {
      st.head = (uint8_t)((st.head + 1) % ThermalDriftBufCap);
      st.count--;
    }
    if (b_weight_in_serial) {
      Serial.print("TEMP-SLOPE-COMP: veto fast ramp r=");
      Serial.print(recent.slope, 4);
      Serial.print("g/s comp=");
      Serial.println(f_thermalDriftCompensation, 3);
    }
    return;
  }

  if (st.fastRampBlocked) {
    if (now - st.lastFastRampMs < ThermalDriftRecentWindowMs) return;
    st.fastRampBlocked = false;
    st.head = 0;
    st.count = 1;
    st.bufT[0] = now;
    st.bufY[0] = rawWeight;
    st.candSign = 0;
    st.candCount = 0;
    st.evalInit = false;
  }

  if (st.qualified && dtMs > 0) {
    float c = f_thermalDriftCompensation + st.rate * ((float)dtMs * 0.001f);
    if (c > ThermalDriftMaxComp) c = ThermalDriftMaxComp;
    else if (c < -ThermalDriftMaxComp) c = -ThermalDriftMaxComp;
    f_thermalDriftCompensation = c;
  }

  if (!st.evalInit) {
    st.evalInit = true;
    st.lastEvalMs = now;
  } else if ((now - st.lastEvalMs) >= (unsigned long)ThermalDriftEvalMs) {
    st.lastEvalMs = now;
    thermalDriftEvaluate(now, samplesInUse);
  }
}

#endif
