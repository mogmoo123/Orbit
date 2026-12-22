"""Tree interchange without touching the app, installed workers, or real files."""
from io import BytesIO
import stat
import tempfile
import unittest
from unittest.mock import patch
import warnings
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED, ZIP_STORED

import portable
from portable import export_tree, import_tree
from store import Store


def package(*items, method=ZIP_DEFLATED):
    output = BytesIO()
    with ZipFile(output, "w", method) as archive, warnings.catch_warnings():
        warnings.filterwarnings("ignore", message="Duplicate name")
        for path, data in items:
            archive.writestr(path, data)
    return output.getvalue()


class PortableTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = Store(folder.name)

    def restore(self, data, name="복원", parent=None):
        with self.store.transaction() as db:
            return import_tree(self.store, db, name=name, parent=parent, content=data)

    def archive(self, root=None):
        with self.store.transaction(False) as db:
            return export_tree(db, root)

    def contents(self, root=None):
        with ZipFile(BytesIO(self.archive(root))) as z:
            self.assertIsNone(z.testzip())
            return {i.filename: z.read(i).decode("utf-8") for i in z.infolist()}

    def test_export_only_current_inputs_and_empty_folders(self):
        with self.store.transaction() as db:
            branch = self.store.edit(db, dict(name="구조 최적화", kind="branch"))["id"]
            self.store.edit(db, dict(name="빈 브랜치", kind="branch", parent=branch))
            doc = self.store.edit(db, dict(name="입력", kind="file", parent=branch, input="! HF SP"))
            self.store.submit(db, dict(document=doc["id"], revision=1, cores=1, maxcore=100))
            self.store.edit(db, dict(id=doc["id"], revision=1, input="# 수정본\r\n! HF Opt\r\n"))
            db.execute("INSERT INTO config VALUES ('private','PRIVATE-MARKER')")
        expected = {"빈 브랜치/": "", "입력.inp": "# 수정본\r\n! HF Opt\r\n"}
        self.assertEqual(self.contents(branch), expected)
        all_files = self.contents()
        self.assertEqual(len(all_files), 6)
        self.assertIn("Examples/water_freq.inp", all_files)
        self.assertEqual(all_files["구조 최적화/입력.inp"], expected["입력.inp"])
        self.assertNotIn("PRIVATE-MARKER", str(all_files))
        result = self.restore(self.archive(branch))
        self.assertEqual(self.contents(result["id"]), expected)
        self.assertEqual(result["count"], 1)
        self.assertEqual(result["skipped"], 0)

    def test_implicit_parents_explicit_directories_and_ignored_files(self):
        text = "\ufeff! HF def2-SVP SP\r\n* xyz 0 1\r\nHe 0 0 0\r\n*\r\n"
        data = package(("가/나/A.INP", text), ("폴더/", ""), ("가/나/", ""),
                       ("가/B.inp", ""), ("가/C.out", b"\xff"), ("launcher.cmd", b"ignored"),
                       ("no/input/only.xyz", b""), ("empty/deep/", b""))
        with self.store.transaction() as db:
            parent = self.store.edit(db, dict(name="원본", kind="branch"))["id"]
        answer = self.restore(data, parent=parent)
        self.assertEqual(answer["count"], 2)
        self.assertEqual(answer["skipped"], 3)
        self.assertEqual(self.contents(answer["id"]), {
            "가/나/A.INP": text, "폴더/": "", "가/B.inp": "", "empty/deep/": ""})
        with self.store.transaction(False) as db:
            first = self.store.get(db, "tree/" + answer["first"])
            self.assertEqual(first["input"], text)
            self.assertEqual(self.store.get(db, "tree/" + answer["id"])["parent"], parent)
            self.assertEqual(self.store.state(db)["jobs"], [])

    def test_empty_branch_roundtrip_and_non_inputs_never_launched(self):
        a = self.restore(package(("readme.txt", "ignored")))
        self.assertEqual((a["count"], a["skipped"], a["first"]), (0, 1, None))
        b = self.restore(self.archive(a["id"]), name="빈 폴더")
        self.assertEqual((b["count"], b["skipped"], b["first"]), (0, 0, None))
        self.assertEqual(self.contents(b["id"]), {})

    def test_korean_legacy_zip_names(self):
        for encoding in ("utf-8", "cp949"):
            filename = "메탄".encode(encoding) + b".inp"
            placeholder = "a" * (len(filename) - 4) + ".inp"
            data = package((placeholder, "! HF SP")).replace(placeholder.encode(), filename)
            result = self.restore(data, name=encoding)
            self.assertEqual(self.contents(result["id"]), {"메탄.inp": "! HF SP"})

    def test_reject_duplicate_file_branch_and_casefold_collisions(self):
        before = self.contents()
        for first, other in (("A.inp", "A.inp"), ("A.inp", "a.INP"), ("가.inp", "가.inp"),
                             ("abc/", "abc/"), ("A.inp", "A.inp/nested.inp"),
                             ("a/b.inp", "A/c.inp"), ("A.inp/a.inp", "a.inp")):
            with self.subTest(first=first, other=other), self.assertRaises(ValueError):
                self.restore(package((first, ""), (other, "")))
        for duplicate in ("Examples", "examples"):
            with self.assertRaises(ValueError):
                self.restore(package(("empty.inp", "")), name=duplicate)
        self.assertEqual(self.contents(), before)

    def test_reject_unsafe_paths_and_links_even_when_not_inputs(self):
        special = ZipInfo("외부.inp")
        special.create_system = 3
        special.external_attr = (stat.S_IFLNK | 0o777) << 16
        with self.assertRaises(ValueError):
            self.restore(package((special, "outside")))
        for path in ("../a.inp", "/x.inp", "a/./b.inp", "z/../a.inp", "a//b.inp", "aux.inp",
                     "LPT4.inp", "abc./file.inp", "C:/file.inp", "a:stream.inp", "../ignored.txt",
                     "bad\nname.inp", "x /a.inp", "a/"*129 + "b.inp"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                self.restore(package((path, "")))
        data = package(("tmpx.inp", ""))
        # Raw backslashes and NULs are normalized by ZipInfo on some systems.
        for unsafe in (b"tmp\x00.inp", b"..\\x.inp"):
            with self.assertRaises(ValueError):
                self.restore(data.replace(b"tmpx.inp", unsafe))

    def test_bad_archive_and_bad_input_leave_no_partial_tree(self):
        intact = package(("normal.inp", b"KEEP"), ("bad.inp", b"BBBB"), method=ZIP_STORED)
        for bad in (b"", b"not a ZIP", intact[:-8], intact.replace(b"BBBB", b"CCCC"),
                    package(("first.inp", "! HF SP"), ("bad.inp", b"\xff\xff")),
                    package(("bad.inp", b"\x00")),
                    package(("oversize.inp", "한"*333334))):
            with self.store.transaction() as db:
                with self.assertRaises(ValueError):
                    import_tree(self.store, db, name="new", parent=None, content=bad)
                self.assertIsNone(db.execute("SELECT id FROM tree WHERE name='new'").fetchone())

    def test_file_instead_of_branch_or_unknown_parent(self):
        with self.store.transaction(False) as db:
            doc = db.execute("SELECT id FROM tree WHERE kind='file' LIMIT 1").fetchone()[0]
        for parent in (doc, "0"*32, ""):
            with self.assertRaises(ValueError):
                self.archive(parent)
            with self.assertRaises(ValueError):
                self.restore(package(), parent=parent)

    def test_size_caps_count_non_inputs_and_implicit_directories(self):
        self.assertEqual((portable.LIMIT, portable.MAX_INPUT, portable.MAX_ENTRIES),
                         (25 * 1024**2, 1_000_000, 1000))
        with patch.object(portable, "LIMIT", 1000):
            with self.assertRaisesRegex(ValueError, "25 MiB"):
                self.restore(package(("a.inp", "b"*900), ("other.out", "c"*101)))
            with self.assertRaisesRegex(ValueError, "25 MiB"):
                self.restore(package(("a.inp", "a"*980), method=ZIP_STORED))
            with self.assertRaisesRegex(ValueError, "25 MiB"):
                self.archive()
        with patch.object(portable, "MAX_ENTRIES", 2):
            with self.assertRaisesRegex(ValueError, "1,000"):
                self.restore(package(("folder/sub/main.inp", "")))
            with self.assertRaisesRegex(ValueError, "1,000"):
                self.restore(package(("a.out", ""), ("b.out", ""), ("c.inp", "")))
            with self.assertRaisesRegex(ValueError, "1,000"):
                self.archive()

    def test_max_stem_automatically_suffixed_by_store(self):
        stem = "a" * 100
        with self.store.transaction() as db:
            branch = self.store.edit(db, dict(name="src", kind="branch"))["id"]
            self.store.edit(db, dict(name=stem, parent=branch, kind="file", input="! SP"))
        back = self.restore(self.archive(branch))
        self.assertEqual(self.contents(back["id"]), {stem + ".inp": "! SP"})


if __name__ == "__main__":
    unittest.main()
