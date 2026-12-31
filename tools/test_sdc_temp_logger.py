#!/usr/bin/env python3
import unittest
from sdc_temp_logger import Plateau, decode

def frame(op,a,b):
    raw=bytes([3,op])+a.to_bytes(2,"big",signed=True)+b.to_bytes(2,"big",signed=True)
    chk=0
    for x in raw:chk ^= x
    return raw+bytes([chk])

class TestDecode(unittest.TestCase):
    def test_temperatures_and_invalid(self):
        self.assertEqual(decode(frame(0xD0,-55,421)),(0xD0,True,None,-5.5,42.1))
        self.assertEqual(decode(frame(0xD0,-32768,-32768)),(0xD0,True,None,None,None))
        self.assertEqual(decode(frame(0xCE,-3012,0)),(0xCE,True,-301.2,None,None))
        self.assertFalse(decode(frame(0xCF,2300,0)[:-1]+b"\x00")[1])
    def test_short(self):
        self.assertFalse(decode(b"\x03\xd0")[1])

class TestPlateau(unittest.TestCase):
    def setup(self):
        self.events=[]
        self.d=Plateau(lambda event,tick,ts,details:self.events.append((event,tick,details)))
    def series(self,start,end,weight):
        # Exact ticks on a tenth-second grid; end inclusive.
        for tenths in range(round(start*10),round(end*10)+1):
            t=tenths/10
            self.d.feed(t,str(t),weight(t) if callable(weight) else weight)
    def zero_pour(self):
        self.series(0,1,0)
        self.series(1.1,2,100)
    def test_stable_retrospective(self):
        self.setup(); self.zero_pour()
        self.series(2.1,16.3,lambda t:225+(round(t*10)%3)/10)
        self.assertEqual([x[0] for x in self.events],["T0_CANDIDATE","T0_CONFIRMED"])
        self.assertAlmostEqual(self.events[-1][2]["t0_monotonic_s"],2.1)
        self.assertGreaterEqual(self.events[-1][1],16.1)
    def test_resume_pour(self):
        self.setup(); self.zero_pour()
        self.series(2.1,8,220)
        self.series(8.1,9,230)
        self.series(9.1,24,234)
        cand=[x for x in self.events if x[0]=="T0_CONFIRMED"]
        self.assertEqual(len(cand),1); self.assertAlmostEqual(cand[0][2]["t0_monotonic_s"],9.1)
        self.assertIn("PLATEAU_RESTART",[x[0] for x in self.events])
    def test_gap(self):
        self.setup(); self.zero_pour()
        self.series(2.1,5.9,225)
        self.series(7,12,225)
        self.series(13,27.2,225)
        self.assertEqual([x[0] for x in self.events],["T0_CANDIDATE","PLATEAU_RESTART","T0_CANDIDATE","T0_CONFIRMED"])
        self.assertEqual(self.events[-1][2]["t0_monotonic_s"],13)
    def test_without_zero_never_trigger(self):
        self.setup(); self.series(0,30,225)
        self.assertIsNone(self.d.confirmed)

if __name__=="__main__":
    unittest.main()
