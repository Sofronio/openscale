from firmware_host import ROOT, runCpp
from test_energy_stage0_contract import body

def main():
    protocol = (ROOT / "include" / "decent_protocol.h").read_text()
    signature = "static inline void buildTempDiagnosticPacket(\n    byte (&data)[7], int16_t ntcTenths, int16_t mcuTenths)"
    code = r"""
#include <cassert>
#include <cmath>
#include <cstdint>
#include <span>
#include <vector>
#include <math.h>
using std::isfinite;
using byte = uint8_t;
constexpr byte modelByte = 3;
#define ADS1115ADC
#define HDS_SDC_TEMP_DIAGNOSTIC 1
#define ADS1X15_REG_CONFIG_OS_SINGLE 0x8000
#define ADS1X15_REG_CONFIG_OS_MASK 0x8000
#define ADS1X15_REG_CONFIG_MUX_SINGLE_2 0x6000
#define ADS1X15_REG_CONFIG_MUX_SINGLE_3 0x7000
#define GAIN_ONE 0x0200
#define ADS1X15_REG_CONFIG_MODE_SINGLE 0x0100
#define RATE_ADS1115_860SPS 0x00E0
#define ADS1X15_REG_CONFIG_CQUE_NONE 0x0003
#define ADS1X15_REG_POINTER_CONFIG 1
#define ADS1X15_REG_POINTER_CONVERT 0
#define ADS1X15_ADDRESS 0x48
#include "temp_diagnostic_state.h"
TempDiagnosticState tempDiagnosticState;
bool b_hasFuelGauge=false;
bool fuelGaugeLegacyHardware(){return true;}
unsigned long fakeMs=0;
unsigned long millis(){return fakeMs;}
float temperatureRead(){return 33.2f;}
uint16_t currentConfig=0;
bool readBatteryRegister(uint8_t reg,uint16_t &v){
 if(reg==1){v=currentConfig;return true;}
 if(reg!=0)return false;
 if((currentConfig&0x7000)==0x6000){v=13200;return true;}
 if((currentConfig&0x7000)==0x7000){v=26400;return true;}
 return false;
}
struct FakeWire{
 std::vector<uint8_t> w;
 void beginTransmission(int){w.clear();}
 void write(uint8_t v){w.push_back(v);}
 int endTransmission(){assert(w.size()==3&&w[0]==1);currentConfig=(uint16_t(w[1])<<8)|w[2];return 0;}
} Wire;
int sent=0;
void sendBleTempDiagnostic(){++sent;}
#include "temp_diagnostic.h"
#include "decent_protocol_frame.h"
"""
    code += signature + " {" + body(protocol, signature) + "}\n"
    code += r"""
int main(){
 assert(tempDiagnosticConfig(0x6000)==0xE3E3);
 assert(tempDiagnosticConfig(0x7000)==0xF3E3);
 assert(tempDiagnosticNtcTenthsFromCounts(13200,26400)==250);
 float R=10000.0f*expf(3380.0f*(1.0f/313.15f-1.0f/298.15f));
 int16_t adc=static_cast<int16_t>(roundf(26400.0f*R/(10000.0f+R)));
 assert(abs(tempDiagnosticNtcTenthsFromCounts(adc,26400)-400)<=1);
 assert(tempDiagnosticNtcTenthsFromCounts(0,26400)==TempDiagnosticInvalidTenths);
 assert(tempDiagnosticNtcTenthsFromCounts(26400,26400)==TempDiagnosticInvalidTenths);
 assert(tempDiagnosticNtcTenthsFromCounts(100,200)==TempDiagnosticInvalidTenths);
 serviceTempDiagnostic(); assert(currentConfig==0xE3E3);
 fakeMs=2; serviceTempDiagnostic(); assert(currentConfig==0xF3E3);
 fakeMs=4; serviceTempDiagnostic(); assert(sent==1);
 assert(tempDiagnosticState.ntcTenths==250);
 assert(tempDiagnosticState.mcuTenths==332);
 fakeMs=5; serviceTempDiagnostic(); assert(sent==1);
 byte data[7]; buildTempDiagnosticPacket(data,250,-15);
 assert(data[0]==3 && data[1]==0xD0 && data[2]==0 && data[3]==250);
 assert(data[4]==0xFF && data[5]==0xF1 && data[6]==decentPacketChecksum(data));
 buildTempDiagnosticPacket(data,TempDiagnosticInvalidTenths,332);
 assert(data[2]==0x80 && data[3]==0 && data[4]==1 && data[5]==0x4C);
 b_hasFuelGauge=true;fakeMs=1100;serviceTempDiagnostic();assert(sent==1);
 return 0;
}
"""
    runCpp(code, standard="c++20")
    print("Temp diagnostic real header: ADC MUX, NTC math, invalid, D0 and cadence passed")

if __name__ == "__main__":
    main()
