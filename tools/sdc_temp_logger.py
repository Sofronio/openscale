#!/usr/bin/env python3
"""Exact-device BLE logger for experimental OpenScale SDC + temperature telemetry.

Usage: python3 tools/sdc_temp_logger.py UUID /tmp/new-test [--tare-file /tmp/new-test/tare]
Create the optional sentinel only when the scale is stable and the operator has approved tare.
All logs use UTC timestamps and process-monotonic seconds. No interpolation or auto taring.
"""
import argparse
import asyncio
import csv
import json
import statistics
import time
from collections import deque
from datetime import datetime, timezone
from pathlib import Path
from uuid import UUID

NOTIFY = "0000fff4-0000-1000-8000-00805f9b34fb"
WRITE = "000036f5-0000-1000-8000-00805f9b34fb"
HB = bytes.fromhex("030a03ffff000a")
TARE = bytes.fromhex("030f000000010d")  # keep existing heartbeat option unchanged
PAIR_MAX_GAP = 0.15

def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")

def decode(data):
    data = bytes(data)
    op = data[1] if len(data) >= 2 else -1
    chk = 0
    for b in data[:6]:
        chk ^= b
    valid = len(data) == 7 and data[0] == 3 and chk == data[6]
    def tenth(raw):
        return None if raw == b"\x80\x00" else int.from_bytes(raw, "big", signed=True) / 10
    g = int.from_bytes(data[2:4], "big", signed=True) / 10 if valid and op in (0xCE, 0xCF) else None
    ntc = tenth(data[2:4]) if valid and op == 0xD0 else None
    chip = tenth(data[4:6]) if valid and op == 0xD0 else None
    return op, valid, g, ntc, chip

class Plateau:
    """Detect zero -> pour -> stable target, with an explicit guard against resumed pour."""
    def __init__(self, emit=lambda *_: None):
        self.emit = emit
        self.reset()
    def reset(self):
        self.zero_seen = False
        self.rose = False
        self.samples = deque()
        self.last = None
        self.candidate = None
        self.confirmed = None
    def gap(self, tick, ts, reason):
        if self.candidate is not None and self.confirmed is None:
            self.emit("PLATEAU_RESTART", tick, ts, {"reason": reason, "candidate_t0":self.candidate[0]})
        self.samples.clear()
        self.last = None
        if self.confirmed is None:
            self.candidate = None
    def feed(self, tick, ts, g):
        if self.confirmed is not None:
            return
        if self.last is not None and (tick-self.last > 0.6 or tick < self.last):
            self.gap(tick, ts, "CE gap >0.6s or nonmonotonic")
        self.last = tick
        if abs(g) <= 0.5:
            self.zero_seen = True
            self.rose = False
            if self.candidate:
                self.emit("PLATEAU_RESTART", tick, ts, {"reason":"returned to zero"})
                self.candidate = None
            self.samples.clear()
            return
        if self.zero_seen and g >= 20:
            self.rose = True
        if not self.rose:
            return
        if self.candidate is not None:
            start_tick,start_ts,level,detected = self.candidate
            if g > level + 2 or g < level - 2 or not 200 <= g <= 250:
                self.emit("PLATEAU_RESTART",tick,ts,{"reason":"weight moved >2g or left 200–250g", "candidate_t0":start_tick, "weight_g":g})
                self.candidate = None
                self.samples.clear()
            elif tick - detected >= 10-1e-9:
                self.confirmed = self.candidate
                self.emit("T0_CONFIRMED",tick,ts,{"t0_monotonic_s":start_tick,"t0_utc":start_ts,"candidate_level_g":level,"guard_s":tick-detected})
                return
            else:
                return
        if not 200 <= g <= 250:
            self.samples.clear()
            return
        self.samples.append((tick,ts,g))
        # Keep the first qualifying sample at/before tick-4, but discard any
        # prior samples outside the minimally sufficient retrospective window.
        while len(self.samples) > 1 and self.samples[1][0] <= tick-4+1e-9:
            self.samples.popleft()
        if tick - self.samples[0][0] >= 4-1e-9:
            vals = [x[2] for x in self.samples]
            if max(vals)-min(vals) <= 0.3+1e-9:
                first = self.samples[0]
                self.candidate = (first[0],first[1],statistics.median(vals),tick)
                self.emit("T0_CANDIDATE",tick,ts,{"t0_monotonic_s":first[0],"t0_utc":first[1],"level_g":self.candidate[2],"window_span_g":max(vals)-min(vals),"sample_count":len(vals)})

async def run(args):
    # Import lazily so tests have no BLE dependency.
    from bleak import BleakScanner, BleakClient
    out = args.outdir
    out.mkdir(parents=True,exist_ok=True)
    sentinel = args.tare_file
    if sentinel is not None and sentinel.resolve().parent != out.resolve():
        raise ValueError("tare sentinel must be directly inside outdir")
    if sentinel is not None and sentinel.exists():
        raise FileExistsError("stale tare sentinel; remove it and recreate only after READY")
    stop = out/"stop"
    if stop.exists():
        raise FileExistsError("stale stop sentinel; use a new output directory")
    deadline = time.monotonic() + args.seconds
    # Exclusive creation avoids ambiguous mixed runs.
    with (out/"frames.csv").open("x",newline="",buffering=1) as f, (out/"pairs.csv").open("x",newline="",buffering=1) as p, (out/"temperatures.csv").open("x",newline="",buffering=1) as temp, (out/"events.jsonl").open("x",buffering=1) as e:
        fw,pw,tw = csv.writer(f),csv.writer(p),csv.writer(temp)
        fw.writerow(["session","utc","monotonic_s","opcode","grams","ntc_c","chip_c","payload_hex","valid"])
        pw.writerow(["session","ce_utc","ce_mono_s","cf_utc","cf_mono_s","compensated_g","raw_g","display_minus_raw_g","pair_gap_ms"])
        tw.writerow(["session","utc","monotonic_s","ntc_c","chip_c","ntc_valid","chip_valid"])
        session=0
        def event(name,tick=None,ts=None,details=None):
            record={"event":name,"session":session,"utc":ts or utc_now(),"monotonic_s":time.monotonic() if tick is None else tick}
            record.update(details or {})
            line=json.dumps(record,ensure_ascii=False)
            print(line,file=e,flush=True)
            print(line,flush=True)
        det = Plateau(event)
        attempts=0
        while time.monotonic()<deadline and not stop.exists() and attempts<args.max_failures:
            connected_at=None
            try:
                dev=await BleakScanner.find_device_by_address(args.uuid,timeout=10)
                if not dev or dev.address.upper()!=args.uuid:
                    raise RuntimeError("Exact BLE UUID not found")
                event("FOUND",details={"address":dev.address,"name":dev.name})
                async with BleakClient(dev,timeout=15) as c:
                    session+=1
                    connected_at=time.monotonic()
                    event("CONNECTED")
                    det.gap(connected_at,utc_now(),"new BLE session")
                    pending=None
                    recent=deque()
                    write=c.services.get_characteristic(WRITE)
                    notify_char=c.services.get_characteristic(NOTIFY)
                    if not write or "write" not in write.properties or not notify_char or "notify" not in notify_char.properties:
                        raise RuntimeError("Expected characteristic write-with-response/notify unavailable")
                    def callback(_,data):
                        nonlocal pending
                        tick=time.monotonic(); ts=utc_now()
                        op,valid,g,ntc,chip=decode(data)
                        fw.writerow([session,ts,tick,f"{op:02x}" if op>=0 else "",g,ntc,chip,bytes(data).hex(),int(valid)])
                        if not valid:
                            pending=None
                            return
                        if op==0xCE:
                            pending=(ts,tick,g)
                            recent.append((tick,g))
                            while recent and tick-recent[0][0]>5:
                                recent.popleft()
                            det.feed(tick,ts,g)
                        elif op==0xCF:
                            if pending is not None and 0<=tick-pending[1]<=PAIR_MAX_GAP:
                                pw.writerow([session,pending[0],pending[1],ts,tick,pending[2],g,round(pending[2]-g,3),round((tick-pending[1])*1000,1)])
                            pending=None
                        elif op==0xD0:
                            tw.writerow([session,ts,tick,ntc,chip,int(ntc is not None),int(chip is not None)])
                    await c.start_notify(notify_char,callback)
                    await c.write_gatt_char(write,HB,response=True)
                    event("HEARTBEAT_ACK",details={"count":1})
                    event("READY")
                    last=time.monotonic(); count=1
                    while c.is_connected and time.monotonic()<deadline and not stop.exists():
                        now=time.monotonic()
                        if sentinel is not None and sentinel.exists():
                            # Consume BEFORE sending; never repeat an ambiguous write.
                            if sentinel.is_symlink() or not sentinel.is_file():
                                raise ValueError("invalid tare sentinel")
                            age=time.time()-sentinel.stat().st_mtime
                            sentinel.unlink()
                            vals=[v for _,v in recent]
                            gaps=[b[0]-a[0] for a,b in zip(recent,list(recent)[1:])]
                            if not 0<=age<=3 or not vals or now-recent[-1][0]>.5 or recent[-1][0]-recent[0][0]<3 or max(vals)-min(vals)>.3+1e-9 or max(gaps,default=0)>.6:
                                event("TARE_REJECTED",details={"reason":"stable fresh CE guard failed; sentinel consumed"})
                            else:
                                event("TARE_SUBMIT")
                                det.reset()
                                recent.clear()
                                pending=None
                                await c.write_gatt_char(write,TARE,response=True)
                                event("TARE_ACK")
                        if now-last>=2:
                            await c.write_gatt_char(write,HB,response=True)
                            count+=1; last=time.monotonic()
                            event("HEARTBEAT_ACK",details={"count":count})
                        await asyncio.sleep(.1)
                    event("DISCONNECTED_OR_STOP")
            except Exception as exc:
                event("ERROR",details={"error":repr(exc)})
            finally:
                det.gap(time.monotonic(),utc_now(),"BLE session ended")
            if connected_at and time.monotonic()-connected_at>=60:
                attempts=0
            attempts+=1
            if time.monotonic()<deadline and not stop.exists() and attempts<args.max_failures:
                await asyncio.sleep(min(2*attempts,10))
        event("LOGGER_END",details={"stop_requested":stop.exists(),"failure_count":attempts})

def main():
    p=argparse.ArgumentParser(description=__doc__,formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("uuid",type=lambda s:str(UUID(s)).upper(),help="Exact macOS BLE UUID (case-insensitive)")
    p.add_argument("outdir",type=Path,help="Fresh directory; CSV files created exclusively")
    p.add_argument("--tare-file",type=Path,help="Optional local operator-authorized tare sentinel path inside outdir")
    p.add_argument("--seconds",type=int,default=1800)
    p.add_argument("--max-failures",type=int,default=4)
    a=p.parse_args()
    if not 1<=a.seconds<=7200 or not 1<=a.max_failures<=10:
        p.error("seconds 1–7200, max-failures 1–10")
    asyncio.run(run(a))
if __name__=="__main__":
    main()
