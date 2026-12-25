"""VITATRIX Phase 0 — behavioral fingerprint anchors.

The five HOME baseline scenarios as a regression gate: the exact rng
stream positions documented in docs/HOME_BASELINE.md and reproduced at
the VITATRIX pin. Any behavioral drift — accidental or intentional —
fails this test loudly. Intentional behavior changes must update the
anchors IN THE SAME COMMIT with before/after evidence in the phase
baseline doc, matching the HOME discipline.
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "tools"))

import home_baseline as hb  # tools/home_baseline.py


# Documented anchors — HOME_BASELINE.md Phases 2-5, reproduced at
# VITATRIX pin f71556d and after the Phase 0 brain wiring.
EXPECTED = {
    "A":  "162711158235882831625560801502228077432",
    "B":  "123559919598925362568376537147879652858",
    "B2": "279129891045330471073541584512479290909",
    "C":  "210724789320320934744709985725952489324",
    "D":  "162711158235882831625560801502228077432",
}
EXPECTED_INC = "233193750087604940414945475171846202189"


class TestFingerprints(unittest.TestCase):
    def _fp(self, sim):
        st = sim.rng.bit_generator.state["state"]
        return str(st["state"]), str(st["inc"])

    def test_scenario_a_perch_choice(self):
        state, inc = self._fp(hb.scenario_perch_choice())
        self.assertEqual(state, EXPECTED["A"])
        self.assertEqual(inc, EXPECTED_INC)

    def test_scenario_b_haunt_pull(self):
        state, inc = self._fp(hb.scenario_haunt_pull())
        self.assertEqual(state, EXPECTED["B"])
        self.assertEqual(inc, EXPECTED_INC)

    def test_scenario_b2_haunt_rejected(self):
        state, inc = self._fp(hb.scenario_haunt_rejected())
        self.assertEqual(state, EXPECTED["B2"])
        self.assertEqual(inc, EXPECTED_INC)

    def test_scenario_c_welcome(self):
        state, inc = self._fp(hb.scenario_welcome())
        self.assertEqual(state, EXPECTED["C"])
        self.assertEqual(inc, EXPECTED_INC)

    def test_scenario_d_spatial_off(self):
        state, inc = self._fp(hb.scenario_no_windows())
        self.assertEqual(state, EXPECTED["D"])
        self.assertEqual(inc, EXPECTED_INC)

    def test_a_and_d_identical_streams(self):
        """Spatial awareness adds no rng draws on the REST path —
        A (spatial on) and D (spatial off) must stay bit-identical."""
        a, _ = self._fp(hb.scenario_perch_choice())
        d, _ = self._fp(hb.scenario_no_windows())
        self.assertEqual(a, d)


if __name__ == "__main__":
    unittest.main()
