from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from spectrum import analyze_output

SAMPLE="""IR SPECTRUM
-----------
 Mode   freq       eps      Int      T**2         TX        TY        TZ
       cm**-1   L/(mol*cm) km/mol    a.u.
----------------------------------------------------------------------------
  6:   1750.36   0.016362   82.69  0.002917  (-0.000000 -0.000000  0.054011)
  7:   4148.57   0.005301   26.79  0.000399  ( 0.000000  0.000000  0.019969)
  8:   4244.67   0.014738   74.48  0.001084  ( 0.032917 -0.000000 -0.000000)
THERMOCHEMISTRY AT 298.15K
Temperature         ...   298.15 K
Pressure            ...     1.00 atm
Zero point energy                ...      0.02310883 Eh      14.50 kcal/mol
Total thermal energy                    -75.93539541 Eh
Total Enthalpy                    ...    -75.93445120 Eh
Final entropy term                ...      0.02137026 Eh     13.41 kcal/mol
Final Gibbs free energy         ...    -75.95582146 Eh
"""


class Spectra(unittest.TestCase):
    def parse(self,text):
        with tempfile.TemporaryDirectory() as tmp:
            output=Path(tmp)/"output"
            output.write_bytes(text.encode())
            return analyze_output(output)

    def test_thermo_and_ir(self):
        response=self.parse(SAMPLE)
        self.assertEqual(response["ir"][0],[6,1750.36,82.69])
        self.assertEqual(len(response["ir"]),3)
        self.assertEqual(response["thermo"],[dict(temperature=298.15,pressure=1,
            zpe=0.02310883,enthalpy=-75.93445120,thermal=-75.93539541,ts=0.02137026,gibbs=-75.95582146)])

    def test_skip_unit_mismatch_and_bad_numbers(self):
        response=self.parse(SAMPLE.replace("km/mol","arb").replace("0.02137026","1D999").replace("-75.95582146 Eh","2.0 eV"))
        self.assertNotIn("ts",response["thermo"][0])
        self.assertNotIn("gibbs",response["thermo"][0])
        self.assertFalse(response["ir"])

    def test_no_cross_job_data_and_multiple_temperatures(self):
        tail="THERMOCHEMISTRY AT 300K\nTemperature ... 300 K\n"
        self.assertEqual(self.parse(SAMPLE+tail)["thermo"][1],{"temperature":300})
        result=self.parse(SAMPLE+"Program Version 7.0\n"+tail)
        self.assertEqual(result["thermo"],[{"temperature":300}])
        self.assertEqual(result["ir"],[])

    def test_bounded_read(self):
        with patch("spectrum.MAX_BYTES",len(SAMPLE)+10):
            response=self.parse("ignored\n"*100+SAMPLE)
            self.assertTrue(response["limited"])
            self.assertEqual(len(response["ir"]),3)
