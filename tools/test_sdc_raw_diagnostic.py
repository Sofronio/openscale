from firmware_host import ROOT, runCpp
from test_energy_stage0_contract import body


PROTOCOL = (ROOT / "include" / "decent_protocol.h").read_text(encoding="utf-8")
BLE = (ROOT / "include" / "ble.h").read_text(encoding="utf-8")
PLATFORMIO = (ROOT / "platformio.ini").read_text(encoding="utf-8")


def extractedSource():
    source = r'''
#include <cassert>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <span>
#include "decent_protocol_frame.h"
using byte = uint8_t;
using std::isfinite;
constexpr byte modelByte = 0x03;
float f_displayedValue = 1.5f;
float f_current_raw_value = 0.0f;
int packetCount = 0;
byte packets[2][7] = {};
bool bleCanNotifyCurrent(uint32_t *generation) {
  *generation = 91;
  return true;
}
void bleNotifyReadPacket(const byte *data, size_t length, uint32_t generation) {
  assert(length == 7 && generation == 91);
  assert(packetCount < 2);
  memcpy(packets[packetCount], data, length);
  ++packetCount;
}
'''
    for text, signature in (
        (PROTOCOL, "static inline void encodeWeight(float weight, byte &byte1, byte &byte2)"),
        (PROTOCOL, "static inline void buildWeightPacket(byte (&data)[7])"),
        (PROTOCOL, "static inline void buildRawWeightPacket(byte (&data)[7], float rawWeight)"),
        (BLE, "void sendBleWeight()"),
    ):
        source += signature + " {" + body(text, signature) + "}\n"
    return source


def checkCase(mode):
    define = "" if mode is None else f"#define HDS_SDC_RAW_DIAGNOSTIC {mode}\n"
    diagnostic = mode == "1"
    rawChecks = """
  assert(packetCount == 2);
  assert(packets[1][0] == 0x03 && packets[1][1] == 0xCF);
  assert(packets[1][2] == high && packets[1][3] == low);
  assert(packets[1][4] == 0x00 && packets[1][5] == 0x00);
  assert(packets[1][6] == checksum);
  expectChecksum(1);
""" if diagnostic else """
  assert(packetCount == 1);
"""
    source = define + extractedSource() + r'''
static void expectChecksum(int index) {
  assert(packets[index][6] == decentPacketChecksum(std::span<const uint8_t>(packets[index], 7)));
}
static void expectCe() {
  assert(packets[0][0] == 0x03 && packets[0][1] == 0xCE);
  assert(packets[0][2] == 0x00 && packets[0][3] == 0x0F);
  assert(packets[0][4] == 0x00 && packets[0][5] == 0x00);
  assert(packets[0][6] == 0xC2);
  expectChecksum(0);
}
static void runCase(float raw, byte high, byte low, byte checksum) {
  f_displayedValue = 1.5f;
  f_current_raw_value = raw;
  packetCount = 0;
  sendBleWeight();
  expectCe();
''' + rawChecks + r'''
}
int main() {
  runCase(12.5f, 0x00, 0x7D, 0xB1);
  runCase(-12.5f, 0xFF, 0x83, 0xB0);
  return 0;
}
'''
    runCpp(source, standard="c++20")


def testPlatformioEnvironment():
    environment = PLATFORMIO.split("[env:esp32s3-sdc-raw]", 1)[1].split("[env:", 1)[0]
    assert "extends = env:esp32s3" in environment
    assert "${env:esp32s3.build_flags}" in environment
    assert "-DHDS_SDC_RAW_DIAGNOSTIC=1" in environment


def main():
    testPlatformioEnvironment()
    for mode in (None, "0", "1"):
        checkCase(mode)
    print("SDC raw diagnostic framing, checksum and stock gating passed")


if __name__ == "__main__":
    main()
