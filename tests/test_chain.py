"""Follow-up inputs are execution snapshots, never a merge of worker directives."""
import unittest

from chain import inherit_geometry, validate_pair


PARENT = "! HF def2-SVP Opt\n* xyz 0 1\nO 0 0 0\nH .7 0 .5\nH -.7 0 .5\n*\n"
CHILD = ("# retain\n! B3LYP def2-SVP SP Angs\n%pal nprocs 2 end\n"
         "*xyz +1 2 # cation\nO 1 1 1\nH 2 2 2\nH 3 3 3\n* # end\n%maxcore 1600\n")
ROWS = "o 0.0000000000000123 +.1 3.0D-6\nH .7 0 .6\nH -.7 0 .6\n"
XYZ = "3\nORCA Cartesian coordinates (Angstrom)\n" + ROWS
RESULT = dict(converged=True, xyz=XYZ)


class ChainTests(unittest.TestCase):
    def test_only_atoms_change_and_the_child_keeps_its_charge_spin_and_crlf(self):
        for eol in ("\n", "\r\n", "\r"):
            child = CHILD.replace("\n", eol)
            with self.subTest(eol=eol):
                self.assertIsNone(validate_pair(PARENT, child))
                output = inherit_geometry(child, RESULT)
                self.assertEqual(output, CHILD.replace("O 1 1 1\nH 2 2 2\nH 3 3 3\n", ROWS).replace("\n", eol))

    def test_supported_parent_keywords_ignore_case_and_comments(self):
        for directive in ("!Opt", "! HF TightOpt Freq", "! veryTIGHTopt", "! OptTS", "! COpt",
                          "%method RunTyp=Geom end", "%METHOD\n RunTyp Opt\nend",
                          "! HF # Bohrs # NormalOpt", "!HF\n! LooseOpt", "! SloppyOpt"):
            with self.subTest(directive=directive):
                validate_pair(PARENT.replace("! HF def2-SVP Opt", directive), CHILD)
        for directive in ("! SP", "! NoOpt", "! SP # Opt", "# ! Opt", "! HF OptExtra",
                          "%method RunTyp SP end # RunTyp Opt", "%geom opt end"):
            with self.subTest(directive=directive), self.assertRaisesRegex(ValueError, "Opt"):
                validate_pair(PARENT.replace("! HF def2-SVP Opt", directive), CHILD)

    def test_unit_changes_ambiguous_structures_and_metadata_are_rejected(self):
        for altered in (PARENT.replace("Opt", "Opt Bohrs"), PARENT + "\n!BOHR\n",
                        PARENT + "%coords units angs end", PARENT + "*xyz 0 1\nO 0 0 0\n*",
                        PARENT.replace("O 0 0 0", "O 0 0 0 # note"),
                        PARENT.replace("O 0 0 0", "# custom basis\nO 0 0 0"),
                        PARENT.replace("H .7", "H(1) .7"), PARENT.replace("O 0", "O : 0"),
                        PARENT.replace("O 0 0 0", "O 0 0 0 NewGTO\nend"),
                        PARENT.replace("H .7", "H inf"), PARENT.replace("* xyz 0 1", "* xyz 0 0"),
                        PARENT.rsplit("*", 1)[0], PARENT.replace("* xyz 0 1", "* int 0 1"),
                        "! Opt\n* xyz 0 1\n*\n", PARENT.replace("O 0 0 0", "Xx 0 0 0")):
            with self.subTest(altered=altered):
                with self.assertRaises(ValueError):
                    validate_pair(altered, CHILD)
                with self.assertRaises(ValueError):
                    validate_pair(PARENT, altered)
                with self.assertRaises(ValueError):
                    inherit_geometry(altered, RESULT)

    def test_atom_order_checked_both_at_submission_and_at_dispatch(self):
        with self.assertRaisesRegex(ValueError, "순서"):
            validate_pair(PARENT, CHILD.replace("O 1 1 1\nH 2 2 2", "H 2 2 2\nO 1 1 1"))
        for xyz in (XYZ.replace("o ", "C "), XYZ.replace("3\n", "2\n", 1).rsplit("H ", 1)[0],
                    "3\n\nH .7 0 .6\nO 0 0 0\nH -.7 0 .6\n"):
            with self.subTest(xyz=xyz), self.assertRaisesRegex(ValueError, "순서"):
                inherit_geometry(CHILD, dict(RESULT, xyz=xyz))

    def test_external_files_multi_job_and_commands_are_never_admitted(self):
        for prefix in ("%base mydir\n", '%moinp "x.gbw"\n', "! moread\n", "$new_job\n",
                       "%compound\n", "! ExtOpt\n", "* xyzfile 0 1 a.xyz\n", "%include other.inp\n"):
            with self.subTest(prefix=prefix):
                with self.assertRaises(ValueError):
                    validate_pair(prefix + PARENT, CHILD)
                with self.assertRaises(ValueError):
                    inherit_geometry(prefix + CHILD, RESULT)

    def test_convergence_flag_must_be_boolean_true(self):
        for flag in (None, False, 1, "True"):
            with self.subTest(flag=flag), self.assertRaisesRegex(ValueError, "수렴"):
                inherit_geometry(CHILD, dict(RESULT, converged=flag))
        for malformed in (None, [], {}, {"converged": True}):
            with self.subTest(malformed=malformed), self.assertRaises(ValueError):
                inherit_geometry(CHILD, malformed)

    def test_reject_malformed_nonfinite_or_multiple_xyz_frames(self):
        for xyz in ("", None, 1, ROWS, "3\n" + ROWS, "3\nunits Bohr\n" + ROWS, XYZ + XYZ,
                    XYZ.replace("3\n", "4\n", 1), XYZ.replace(".7", "1E999"), XYZ.replace(".7", "NaN"),
                    XYZ + "%pal nprocs 8 end\n", XYZ.replace("o ", "o\u2028"), XYZ.replace("o ", "o # "),
                    XYZ.replace("o ", "o\t0 "), XYZ.replace(".7", "١"), "3\n\n\n" + ROWS):
            with self.subTest(xyz=xyz), self.assertRaises(ValueError):
                inherit_geometry(CHILD, dict(RESULT, xyz=xyz))

    def test_blank_or_untrusted_xyz_title_is_never_included(self):
        for title in ("", "! Bo# external", "%maxcore 1", "* xyz 0 1"):
            xyz = "\ufeff3\r\n" + title + "\r\n" + ROWS.replace("\n", "\r\n")
            with self.subTest(title=title):
                self.assertEqual(inherit_geometry(CHILD, dict(RESULT, xyz=xyz)), inherit_geometry(CHILD, RESULT))

    def test_byte_limit_includes_the_new_coordinate_rows(self):
        extra = 1_000_000 - len(CHILD.encode()) - len("#한\n".encode())
        near_limit = "#한" + "a" * extra + "\n" + CHILD
        validate_pair(PARENT, near_limit)
        with self.assertRaisesRegex(ValueError, "1 MB"):
            validate_pair(PARENT, near_limit + "\n")
        with self.assertRaisesRegex(ValueError, "1 MB"):
            inherit_geometry(near_limit, RESULT)
        with self.assertRaisesRegex(ValueError, "1 MB"):
            inherit_geometry(CHILD, dict(RESULT, xyz="3\n" + "한" * 340000 + "\n" + ROWS))


if __name__ == "__main__":
    unittest.main()
