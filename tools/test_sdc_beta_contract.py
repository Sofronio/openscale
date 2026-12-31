from pathlib import Path
import subprocess

from firmware_host import runCpp
from test_usb_text_actions_contract import block_after


ROOT = Path(__file__).resolve().parents[1]


def read(relative):
    return (ROOT / relative).read_text(encoding="utf-8")


def require(text, source, label):
    assert text in source, f"missing {label}: {text}"


def test_sources():
    storage = read("include/storage.h")
    parameter = read("include/parameter.h")
    thermal = read("include/thermal_drift.h")
    scale_drift = read("include/scale_drift.h")
    display = read("include/display_continuity.h")
    menu = read("include/menu.h")
    hds = read("src/hds.ino")
    protocol = read("include/decent_protocol.h")
    usb = read("include/usbcomm.h")
    websocket = read("include/websocket.h")
    espnow = read("include/espnow.h")
    power = read("include/power.h")
    drs = read("include/hds_drs.h")

    require('KEY_SDC_BETA = "sdc_beta"', storage, "SDC storage key")
    assert "KEY_SDC_BETA" not in block_after(storage, "inline bool storageHasAllSettings()")
    assert "KEY_SDC_BETA" not in block_after(storage, "inline bool storageEnsureDefaults()")

    for key, value in {
        "ThermalDriftWindowMs": "6000",
        "ThermalDriftSlowWindowMs": "20000",
        "ThermalDriftMinSamples": "40",
        "ThermalDriftSlowMinSamples": "80",
        "ThermalDriftRecentWindowMs": "2000",
        "ThermalDriftRecentMinSamples": "12",
        "ThermalDriftEvalMs": "1000",
        "ThermalDriftMaxRms": "0.06f",
        "ThermalDriftRmsNoiseMult": "2.0f",
        "ThermalDriftKeepRmsMult": "2.0f",
        "ThermalDriftMinRate": "0.004f",
        "ThermalDriftMaxRate": "0.15f",
        "ThermalDriftSignK": "4.5f",
        "ThermalDriftKeepSignK": "2.5f",
        "ThermalDriftOutlierG": "0.1f",
        "ThermalDriftOutlierRmsMult": "4.0f",
        "ThermalDriftKeepOutlierMult": "2.0f",
        "ThermalDriftSlowConsistFrac": "0.5f",
        "ThermalDriftConfirmWindows": "2",
        "ThermalDriftEmaAlpha": "0.5f",
        "ThermalDriftMaxComp": "15.0f",
        "ThermalDriftJumpG": "1.0f",
        "ThermalDriftSoftJumpG": "0.5f",
        "ThermalDriftMaxGapMs": "600",
        "ThermalDriftBufCap": "240",
    }.items():
        require(f"{key} = {value}", parameter, "thermal drift bound")

    require("static bool b_sdcBetaEnabled = false;", parameter, "default-off SDC flag")
    require("static float f_thermalDriftCompensation = 0.0f;", parameter, "slope compensation")
    require("static float f_presentedValue = 0.0f;", parameter, "presented weight")
    require("static DisplayContinuityState displayContinuityState = {};", parameter, "continuity state")

    require("const float slope = sxy / sxx;", thermal, "adaptive OLS slope")
    require("if (f_maxDriftCompensation <= 0.0f || !b_sdcBetaEnabled)", thermal, "master drift gate")
    require("resetThermalDriftCompensation();", thermal, "thermal reset")
    require("st.rate = ThermalDriftEmaAlpha * slope + (1.0f - ThermalDriftEmaAlpha) * st.rate;", thermal, "EMA rate")
    require("if (c > ThermalDriftMaxComp) c = ThermalDriftMaxComp;", thermal, "positive clamp")
    require("if (st.qualSlow)", thermal, "dual window state")
    require("const bool hs = thermalDriftFitAt(now, (unsigned long)ThermalDriftWindowMs", thermal, "short window fit")
    require("const bool hl = thermalDriftFitAt(now, (unsigned long)ThermalDriftSlowWindowMs", thermal, "long window fit")
    require("out->rmsLim = rmsLim;", thermal, "fit rms bound")
    require("out->sigLim = sigLim;", thermal, "fit significance bound")
    require("(unsigned long)ThermalDriftRecentWindowMs, ThermalDriftRecentMinSamples", thermal, "recent fast-ramp fit")
    require("fabsf(recent.slope) > ThermalDriftMaxRate", thermal, "explicit fast slope veto")
    require("recent.rms <= recent.rmsLim && recent.maxRes <= recent.outLim", thermal, "clean fast-ramp fit")
    require("fabsf(recent.slope) >= recent.sigLim", thermal, "significant fast-ramp fit")
    veto = block_after(thermal, "if (fastRampVeto) {")
    assert "f_thermalDriftCompensation = 0" not in veto
    require("st.qualified = false;", veto, "veto clears qualification")
    require("st.candCount = 0;", veto, "veto clears candidate")
    require("st.rate = 0.0f;", veto, "veto clears rate")
    require("return;", veto, "veto skips integration and evaluation")
    require("(now - st.bufT[st.head]) > (unsigned long)ThermalDriftRecentWindowMs", veto, "veto trims to recent window")

    reset_body = block_after(scale_drift, "inline void resetDriftCompensation()")
    require("resetThermalDriftCompensation();", reset_body, "reset covers SDC")
    update_body = block_after(scale_drift, "inline void updateDriftCompensation(")
    require("if (thermalDriftActive())", update_body, "anti double compensation")
    require("inline void setSdcBetaEnabled(bool enabled)", scale_drift, "SDC toggle apply")
    require("inline void resetScalePresentation(float value)", scale_drift, "presentation reset")

    require("f_maxDriftCompensation = storageGetFloat(KEY_DRIFT_MAX, 0.05f);", hds, "drift setting load")
    require("b_sdcBetaEnabled = storageGetBool(KEY_SDC_BETA, false);", hds, "SDC setting load")
    require("updateThermalDriftCompensation(raw_weight, scale.getSamplesInUse());", hds, "thermal update call")
    require("float temperature_compensated = raw_weight - f_driftCompensation - f_thermalDriftCompensation;", hds, "total compensation")
    assert hds.index("updateThermalDriftCompensation(raw_weight, scale.getSamplesInUse());") < hds.index("updateDriftCompensation(raw_weight);")
    require("resetThermalDriftCompensation();", block_after(hds, "bool pureScale(bool menuSample = false) {"), "invalid sample reset")
    require("f_presentedValue = displayContinuityUpdate(displayContinuityState,", hds, "presentation update")
    require("hdsDrsIsActive() ||", hds, "DRS presentation bypass")
    require("b_extraction || menuSample ||", hds, "mode presentation bypass")
    require("return f_current_raw_value - f_driftCompensation - f_thermalDriftCompensation;", hds, "grinder total compensation")
    require("resetScalePresentation(0.0f);", hds, "tare and ADC presentation reset")
    require("resetScalePresentation(f_displayedValue);", hds, "zero mismatch presentation reset")
    require('if (b_sdcBetaEnabled) {\n          Serial.print("g | SlopeComp: ");', hds, "beta-only slope diagnostics")

    require("float weight = f_displayedValue;", protocol, "legacy weight packet")
    assert protocol.count("float weight = f_displayedValue;") == 2
    require("Serial.println(f_displayedValue);", usb, "legacy USB text weight")
    require("websocketReadings.grams = f_displayedValue;", websocket, "legacy websocket snapshot")
    require("coffeeData.f_displayedValue = f_displayedValue;", espnow, "legacy ESP-NOW weight")
    require("sendWebsocketWeightAll(f_displayedValue, nowMs)", hds, "legacy websocket send")
    assert "f_presentedValue" not in protocol + usb + websocket + espnow
    update_oled = block_after(hds, "void updateOled() {")
    require("b_sdcBetaEnabled ? f_presentedValue : f_displayedValue", update_oled, "OLED-only presented weight")
    signature = block_after(hds, "uint32_t energyDisplaySignature(unsigned long now) {")
    require("const float oledWeight = b_sdcBetaEnabled ? f_presentedValue : f_displayedValue;", signature, "OLED-only signature weight")
    assert "lroundf(f_presentedValue * 10.0f)" not in signature
    require("grinderRuntimeTick(f_displayedValue", hds, "grinder stays internal")
    require("grinderReadClient(f_displayedValue)", read("include/grinder_shutdown.h"), "grinder shutdown stays internal")
    require("autoOffWeightActivity.update(now, f_displayedValue)", power, "auto-off stays internal")
    drs_enter = block_after(drs, "inline void hdsDrsEnterExtraction(")
    require("const float dose = f_displayedValue;", drs_enter, "DRS dose stays internal")
    require("drsExtractionWeight = drsEspressoPrimeTarePending ? 0.0f : f_displayedValue;", drs_enter, "DRS extraction stays internal")

    require("DisplayContinuityDeadbandG = 0.20f;", display, "deadband bound")
    require("DisplayContinuityBudgetG = 0.40f;", display, "budget bound")
    require("DisplayContinuitySlewGps = 0.30f;", display, "slew bound")
    require("DisplayContinuityBudgetSlewGps = 0.60f;", display, "budget slew bound")
    require("DisplayContinuityStepBypassG = 0.40f;", display, "step bypass")
    require("DisplayContinuityMaxHoldMs = 5000;", display, "stale hold bound")
    require("DisplayContinuityGapMs = 600;", display, "presentation gap")

    require('char menuSdcLabel[] = "SDC Beta o";', menu, "SDC menu label")
    require("const Menu menuSdc = { menuSdcLabel, toggleSdcBeta, NULL, &menuScale };", menu, "SDC menu row")
    scale_menu = " ".join(block_after(menu, "const Menu *const scaleMenu[]").split())
    assert "&menuDriftComp, &menuSdc," in scale_menu
    require("void toggleSdcBeta();", menu, "SDC toggle prototype")
    toggle = block_after(menu, "void toggleSdcBeta() {")
    require("const bool enabled = !b_sdcBetaEnabled;", toggle, "toggle state")
    require("const bool stored = storagePutBool(KEY_SDC_BETA, enabled);", toggle, "toggle persistence")
    require("if (stored) setSdcBetaEnabled(enabled);", toggle, "failed save keeps runtime")
    require("updateToggleLabel(menuSdcLabel, b_sdcBetaEnabled);", toggle, "toggle label")
    require('showStoredAction("SDC Beta", enabled, stored);', toggle, "toggle feedback")
    require("updateToggleLabel(menuSdcLabel, b_sdcBetaEnabled);", block_after(menu, "void refreshMenuRows() {"), "refresh SDC row")


def test_menu_toggle_runtime():
    menu = read("include/menu.h")
    prototype = "void toggleSdcBeta();"
    toggle_marker = "void toggleSdcBeta() {"
    assert menu.count(toggle_marker) == 1
    toggle = toggle_marker + block_after(
        menu[menu.index(prototype) + len(prototype):], toggle_marker) + "}"
    update_label = "inline void updateToggleLabel(char *label, bool enabled) {" + block_after(menu, "inline void updateToggleLabel(char *label, bool enabled)") + "}"
    runCpp(
        r"""
        #include <cassert>
        #include <string.h>
        #include <string>
        constexpr const char *KEY_SDC_BETA = "sdc_beta";
        bool b_sdcBetaEnabled = false;
        char menuSdcLabel[] = "SDC Beta o";
        bool writeSucceeds = true;
        int writes = 0, applies = 0;
        std::string storedKey, actionLabel;
        bool actionEnabled = false, actionStored = false;
        bool storagePutBool(const char *key, bool value) {
          ++writes;
          storedKey = key;
          (void)value;
          return writeSucceeds;
        }
        void setSdcBetaEnabled(bool enabled) {
          ++applies;
          b_sdcBetaEnabled = enabled;
        }
        void showStoredAction(const char *label, bool enabled, bool stored) {
          actionLabel = label;
          actionEnabled = enabled;
          actionStored = stored;
        }
        __UPDATE_LABEL__
        __TOGGLE__
        int main() {
          toggleSdcBeta();
          assert(writes == 1 && storedKey == KEY_SDC_BETA && applies == 1);
          assert(b_sdcBetaEnabled && menuSdcLabel[strlen(menuSdcLabel) - 1] == 'x');
          assert(actionLabel == "SDC Beta" && actionEnabled && actionStored);
          toggleSdcBeta();
          assert(writes == 2 && applies == 2);
          assert(!b_sdcBetaEnabled && menuSdcLabel[strlen(menuSdcLabel) - 1] == 'o');
          writeSucceeds = false;
          toggleSdcBeta();
          assert(writes == 3 && applies == 2 && !b_sdcBetaEnabled);
          assert(menuSdcLabel[strlen(menuSdcLabel) - 1] == 'o');
          assert(actionLabel == "SDC Beta" && actionEnabled && !actionStored);
        }
        """.replace("__TOGGLE__", toggle).replace("__UPDATE_LABEL__", update_label)
    )


def test_plugin_patch_context():
    subprocess.run(
        ["git", "apply", "--check", "plugins/pressensor/patches/main.patch"],
        cwd=ROOT, check=True,
    )


def main():
    test_sources()
    test_menu_toggle_runtime()
    test_plugin_patch_context()
    print("SDC beta source, OLED-only presentation, menu persistence, and plugin patch context checks passed")


if __name__ == "__main__":
    main()
