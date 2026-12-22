import csv
import tempfile
import unittest
from pathlib import Path

import clean


class CleanTest(unittest.TestCase):
    def run_on(self, data):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "list.csv"
            source.write_bytes(data)
            clean.main([str(source)])
            with open(Path(folder) / "list.clean.csv", encoding="utf-8-sig", newline="") as f:
                return list(csv.DictReader(f)), (Path(folder) / "list.report.txt").read_text(encoding="utf-8")

    def test_sample(self):
        rows, report = self.run_on(Path(__file__).with_name("contacts.csv").read_bytes())
        self.assertEqual(len(rows), 4)
        self.assertEqual(rows[0], {"Full name": "Marie Durand", "E-mail": "marie.durand@example.com", "Phone": "+33612345678",
                                   "Signup date": "2026-04-03", "City": "Lyon"})
        self.assertIn("City differs, kept 'Lyon', dropped 'Lyon 3e'", report)
        for bad in ("paul.martin@example", "'12'", "'soon'"):
            self.assertIn(bad, report)

    def test_phone(self):
        self.assertEqual(clean.clean_phone("+44 (0)20 7946 0958"), "+442079460958")
        self.assertIsNone(clean.clean_phone("call me"))

    def test_impossible_date(self):
        self.assertIsNone(clean.clean_date("31/02/2026"))

    def test_names_typed_with_care_are_kept(self):
        for name in ("Ana McDonald", "Juan de la Cruz"):
            self.assertEqual(clean.clean_name(name), name)
        self.assertEqual(clean.clean_name("jean-luc o'neil"), "Jean-Luc O'Neil")
        self.assertEqual(clean.clean_row({"Company name": "IBM"})[0], {"Company name": "IBM"})

    def test_windows_file_and_formula(self):
        rows, _ = self.run_on("Name,Note\nLéa,=1+1\n".encode("cp1252"))
        self.assertEqual(rows, [{"Name": "Léa", "Note": "'=1+1"}])

    def test_broken_row_stops(self):
        with self.assertRaises(SystemExit):
            self.run_on(b"a,b\n1\n")


if __name__ == "__main__":
    unittest.main()
