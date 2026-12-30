"""End-to-end verification tests for Naturalyn Labs ELN."""

from __future__ import annotations

import concurrent.futures
import importlib
import io
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


class LabELNTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp_home = Path(tempfile.mkdtemp(prefix="labeln_test_"))
        os.environ["LAB_ELN_HOME"] = str(cls.tmp_home)

        # Import fresh after LAB_ELN_HOME is set
        for mod_name in [m for m in list(sys.modules) if m == "app" or m.startswith("app.")]:
            del sys.modules[mod_name]

        import app.config as cfg
        import app.db as db_mod
        import app.main as main_mod

        cls.cfg = cfg
        cls.db = db_mod
        cls.app = main_mod.create_app()
        cls.client = TestClient(cls.app)
        cls.client.__enter__()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.client.__exit__(None, None, None)
        shutil.rmtree(cls.tmp_home, ignore_errors=True)

    def _auth_header(self, token: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {token}"}

    def _make_png_bytes(self, color=(13, 110, 110)) -> bytes:
        from PIL import Image

        buf = io.BytesIO()
        img = Image.new("RGB", (320, 180), color)
        img.save(buf, format="PNG")
        return buf.getvalue()

    def _make_sample_pdf_bytes(self, text: str = "Sample NMR Spectrum") -> bytes:
        from reportlab.pdfgen import canvas

        buf = io.BytesIO()
        c = canvas.Canvas(buf)
        c.drawString(100, 750, text)
        c.showPage()
        c.save()
        return buf.getvalue()

    def test_01_wal_mode_and_schema(self) -> None:
        with self.db.db_session() as conn:
            mode = conn.execute("PRAGMA journal_mode;").fetchone()[0]
            self.assertEqual(mode.lower(), "wal")
            tables = {
                r[0]
                for r in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
            }
        expected = {
            "users",
            "projects",
            "experiments",
            "reagents",
            "material_usage_log",
            "tlc_plates",
            "attachments",
            "audit_log",
        }
        self.assertTrue(expected.issubset(tables), f"Missing tables: {expected - tables}")

    def test_02_lazy_pdf_imports_not_loaded_at_startup(self) -> None:
        # Confirm heavy PDF modules weren't imported by app.main
        self.assertNotIn("reportlab", sys.modules)
        self.assertNotIn("pypdf", sys.modules)

    def test_02b_stoichiometry_reagent_eq_and_solvent_volume(self) -> None:
        from app.services.stoichiometry import normalize_reagents

        rows = normalize_reagents([
            # LR: 10 g, MW 200 -> 50 mmol, eq = 1.0
            {"chemical_name": "SM", "role": "SM / Substrate", "is_limiting": True, "qty_value": 10.0, "qty_unit": "g", "mw": 200.0},
            # Solid reagent: eq = 1.5, MW 180 (qty omitted) -> mmol = 75, qty = 13.5 g
            {"chemical_name": "Reagent A", "role": "Reagent", "is_limiting": False, "eq": 1.5, "qty_unit": "g", "mw": 180.0},
            # Liquid base: eq = 2.0, MW 101.19, density 0.726, mL -> mmol = 100, qty = 13.938 mL
            {"chemical_name": "TEA", "role": "Base", "is_limiting": False, "eq": 2.0, "qty_unit": "mL", "mw": 101.19, "density": 0.726},
            # Solvent: 20 V -> 20 * 10 g = 200 mL; MW/mmol/density cleared
            {"chemical_name": "DMF", "role": "Solvent", "is_limiting": False, "eq": 20.0, "qty_unit": "mL", "mw": 73.09, "density": 0.944},
        ])
        self.assertAlmostEqual(rows[0]["mmol"], 50.0, places=3)
        self.assertEqual(rows[0]["eq"], 1.0)
        self.assertAlmostEqual(rows[1]["mmol"], 75.0, places=3)
        self.assertAlmostEqual(rows[1]["qty_value"], 13.5, places=3)
        self.assertAlmostEqual(rows[2]["mmol"], 100.0, places=3)
        self.assertAlmostEqual(rows[2]["qty_value"], 13.938, places=2)
        self.assertAlmostEqual(rows[3]["qty_value"], 200.0, places=3)
        self.assertIsNone(rows[3]["mw"])
        self.assertIsNone(rows[3]["mmol"])
        self.assertIsNone(rows[3]["density"])

        # 500 mg (0.5 g) LR + 20 V solvent -> 10 mL; reverse 25 mL / 0.5 g -> 50 V
        rows_mg = normalize_reagents([
            {"chemical_name": "SM", "role": "SM / Substrate", "is_limiting": True, "qty_value": 500.0, "qty_unit": "mg", "mw": 200.0},
            {"chemical_name": "DCM", "role": "Solvent", "eq": 20.0, "qty_unit": "mL"},
            {"chemical_name": "EtOAc", "role": "Solvent", "qty_value": 25.0, "qty_unit": "mL"},
        ])
        self.assertAlmostEqual(rows_mg[1]["qty_value"], 10.0, places=3)
        self.assertAlmostEqual(rows_mg[2]["eq"], 50.0, places=2)

    def test_02c_special_reagents_and_era_hazards(self) -> None:
        from app.services.stoichiometry import detect_era_hazards, normalize_reagents

        # 5.0 g LR, MW 500 -> 10.0 mmol
        rows = normalize_reagents([
            {"chemical_name": "Substrate", "role": "SM / Substrate", "is_limiting": True, "qty_value": 5.0, "qty_unit": "g", "mw": 500.0},
            # n-BuLi 1.6 M in THF, 1.2 eq -> 12 mmol / 1.6 M = 7.5 mL
            {"chemical_name": "n-BuLi (1.6M in THF)", "role": "Base", "calc_mode": "molarity", "conc_value": 1.6, "eq": 1.2, "qty_unit": "mL"},
            # NaH 60% dispersion, MW 24, 1.5 eq -> 15 mmol -> pure 0.36 g -> actual 0.60 g
            {"chemical_name": "NaH (60%)", "role": "Base", "calc_mode": "wt_pct", "mw": 24.0, "conc_value": 60.0, "eq": 1.5, "qty_unit": "g"},
            # 10% Pd/C at 10 wt% loading of 5.0 g LR -> 0.50 g (no MW/mmol)
            {"chemical_name": "10% Pd/C", "role": "Catalyst", "calc_mode": "catalyst_wt", "conc_value": 10.0, "qty_unit": "g"},
            # Benign reagent should NOT trigger ERA
            {"chemical_name": "K2CO3", "role": "Base", "eq": 2.0, "mw": 138.2, "qty_unit": "g"},
        ])
        self.assertAlmostEqual(rows[0]["mmol"], 10.0, places=3)
        # n-BuLi
        self.assertAlmostEqual(rows[1]["mmol"], 12.0, places=3)
        self.assertAlmostEqual(rows[1]["qty_value"], 7.5, places=3)
        self.assertIsNone(rows[1]["mw"])
        # NaH 60%
        self.assertAlmostEqual(rows[2]["mmol"], 15.0, places=3)
        self.assertAlmostEqual(rows[2]["qty_value"], 0.6, places=3)
        # Pd/C 10 wt%
        self.assertAlmostEqual(rows[3]["qty_value"], 0.5, places=3)
        self.assertIsNone(rows[3]["mw"])
        self.assertIsNone(rows[3]["mmol"])
        self.assertIsNone(rows[3]["eq"])

        # ERA auto-detection
        hazards = detect_era_hazards(rows)
        self.assertIn("n-BuLi (1.6M in THF)", hazards)
        self.assertIn("NaH (60%)", hazards)
        self.assertIn("10% Pd/C", hazards)
        self.assertNotIn("K2CO3", hazards)

        # Benign reaction -> empty hazards
        self.assertEqual(detect_era_hazards([{"chemical_name": "Et3N"}, {"chemical_name": "EtOAc"}]), [])

    def test_03_full_workflow(self) -> None:
        # 1. Setup status -> needs_setup True
        st = self.client.get("/api/auth/status").json()
        self.assertTrue(st["needs_setup"])

        # 2. First-time Admin setup
        setup_res = self.client.post(
            "/api/auth/setup",
            json={"full_name": "Dr. Priya Sharma", "initials": "PS", "pin": "1234"},
        )
        self.assertEqual(setup_res.status_code, 201, setup_res.text)
        admin_token = setup_res.json()["token"]
        admin_id = setup_res.json()["user"]["id"]

        # Duplicate setup blocked
        dup = self.client.post(
            "/api/auth/setup",
            json={"full_name": "Fake Admin", "initials": "FA", "pin": "9999"},
        )
        self.assertEqual(dup.status_code, 409)

        # 3. Admin creates 2 Chemists
        r_a = self.client.post(
            "/api/auth/users",
            headers=self._auth_header(admin_token),
            json={"full_name": "Alice Rao", "initials": "AR", "pin": "2222", "role": "Chemist"},
        )
        self.assertEqual(r_a.status_code, 201)
        alice_id = r_a.json()["user"]["id"]

        r_b = self.client.post(
            "/api/auth/users",
            headers=self._auth_header(admin_token),
            json={"full_name": "Ben Patel", "initials": "BP", "pin": "3333", "role": "Chemist"},
        )
        self.assertEqual(r_b.status_code, 201)
        ben_id = r_b.json()["user"]["id"]

        # Login with wrong PIN fails
        bad_login = self.client.post("/api/auth/login", json={"identifier": "AR", "pin": "0000"})
        self.assertEqual(bad_login.status_code, 401)

        # Login with initials & full name
        alice_token = self.client.post(
            "/api/auth/login", json={"identifier": "ar", "pin": "2222"}
        ).json()["token"]
        ben_token = self.client.post(
            "/api/auth/login", json={"identifier": "Ben Patel", "pin": "3333"}
        ).json()["token"]

        # Chemist cannot create a project
        no_proj = self.client.post(
            "/api/projects",
            headers=self._auth_header(alice_token),
            json={"name": "Nope", "code_prefix": "NOP"},
        )
        self.assertEqual(no_proj.status_code, 403)

        # 4. Admin creates Project LNB
        proj_res = self.client.post(
            "/api/projects",
            headers=self._auth_header(admin_token),
            json={
                "name": "Chiral Series Alpha",
                "code_prefix": "CHI",
                "client_name": "Acme BioPharma",
                "description": "Multi-step asymmetric synthesis",
            },
        )
        self.assertEqual(proj_res.status_code, 201)
        project_id = proj_res.json()["project"]["id"]

        # 5. Concurrent atomic EXP_CODE numbering test (12 simultaneous inserts!)
        def create_one(i: int) -> str:
            res = self.db.create_experiment_atomic(
                project_id=project_id,
                exp_type="T",
                target_no="0001",
                step_code="A1",
                title=f"Parallel run {i}",
                author_id=alice_id if i % 2 == 0 else ben_id,
            )
            return res["exp_code"]

        with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
            codes = list(ex.map(create_one, range(12)))

        expected_codes = {f"CHI-T-0001-A1-{n:03d}" for n in range(1, 13)}
        self.assertEqual(len(codes), 12)
        self.assertEqual(set(codes), expected_codes)

        # Next page preview endpoint reflects LNB-wide sequence (013 after 001..012)
        np_res = self.client.get(
            f"/api/projects/{project_id}/next-page",
            headers=self._auth_header(alice_token),
        )
        self.assertEqual(np_res.status_code, 200)
        self.assertEqual(np_res.json()["next_page_str"], "013")

        # 6. Alice creates an Intermediate experiment via REST API (gets sequential page 013 in same LNB!)
        exp_a_res = self.client.post(
            "/api/experiments",
            headers=self._auth_header(alice_token),
            json={
                "project_id": project_id,
                "exp_type": "INT",
                "target_no": "1",
                "step_code": "a1",
                "title": "Acid Esterification",
            },
        )
        self.assertEqual(exp_a_res.status_code, 201, exp_a_res.text)
        exp_a_id = exp_a_res.json()["experiment"]["id"]
        exp_a_code = exp_a_res.json()["experiment"]["exp_code"]
        self.assertEqual(exp_a_code, "CHI-INT-0001-A1-013")

        # Strict Read/Write Locking: Ben AND Admin get 403 trying to edit/delete Alice's exp
        for tok in (ben_token, admin_token):
            deny_put = self.client.put(
                f"/api/experiments/{exp_a_id}",
                headers=self._auth_header(tok),
                json={"title": "Tampered"},
            )
            self.assertEqual(deny_put.status_code, 403)
            self.assertIn("Read-Only: Created by Alice Rao.", deny_put.json()["detail"])

            deny_del = self.client.delete(
                f"/api/experiments/{exp_a_id}",
                headers=self._auth_header(tok),
            )
            self.assertEqual(deny_del.status_code, 403)

        # 7. Alice saves stoichiometry, % yield, TLC spots, and output (10.0 g)
        save_a = self.client.put(
            f"/api/experiments/{exp_a_id}",
            headers=self._auth_header(alice_token),
            json={
                "procedure": "Charge Acid 1 in MeOH at 0 °C, add H2SO4 dropwise, reflux 4 h.",
                "observation": "Clear pale yellow solution turned homogeneous.",
                "workup": "Quenched with sat. NaHCO3, extracted with EtOAc (3x50 mL).",
                "purification": "Flash column (15% EtOAc/Hexane).",
                "output_name": "Methyl Ester Int-1",
                "output_mw": 200.0,
                "output_qty_g": 10.0,
                "output_qty_unit": "g",
                "nmr_1h": "CDCl3 400 MHz: δ 7.42 (m, 5H), 3.85 (s, 3H).",
                "lcms": "ESI+ m/z 201.1 [M+H]+, 98.5% purity.",
                "conclusion": "Obtained cleanly; proceed to step A2.",
                "reagents": [
                    {
                        "chemical_name": "Starting Acid 1",
                        "role": "SM / Substrate",
                        "is_limiting": True,
                        "qty_value": 10.8,
                        "qty_unit": "g",
                        "mw": 180.0,  # 60 mmol
                        "source_type": "commercial",
                        "source_text": "Sigma #S123",
                    },
                    {
                        "chemical_name": "Methanol",
                        "role": "Solvent",
                        "is_limiting": False,
                        "qty_value": 10.0,
                        "qty_unit": "mL",
                        "density": 0.792,
                        "mw": 32.04,
                        "source_type": "commercial",
                        "source_text": "HPLC Grade",
                    },
                ],
                "tlc": {
                    "solvent_system": "20% EtOAc/Hexane",
                    "visualization": "UV 254 nm, KMnO4",
                    "spots": [
                        {"id": "1", "lane": "SM", "rf": 0.25, "intensity": "major", "color": "#1e293b", "label": "Acid"},
                        {"id": "2", "lane": "Product", "rf": 0.62, "intensity": "major", "color": "#0d9488", "label": "Ester"},
                    ],
                    "notes": "Complete conversion at 4 h.",
                },
            },
        )
        self.assertEqual(save_a.status_code, 200, save_a.text)
        data_a = save_a.json()
        # Theoretical = 60 mmol * 200 / 1000 = 12.0 g; isolated = 10.0 g -> 83.33%
        self.assertAlmostEqual(data_a["experiment"]["output_yield_pct"], 83.33, places=2)
        self.assertEqual(data_a["inventory"]["isolated_qty_g"], 10.0)
        self.assertEqual(data_a["inventory"]["remaining_qty_g"], 10.0)

        # 8. Ben links Alice's LOCKED experiment output as Starting Material (5.0 g)
        sources = self.client.get(
            f"/api/experiments/sources?project_id={project_id}",
            headers=self._auth_header(ben_token),
        ).json()["sources"]
        self.assertTrue(any(s["exp_code"] == exp_a_code for s in sources))

        exp_b_res = self.client.post(
            "/api/experiments",
            headers=self._auth_header(ben_token),
            json={
                "project_id": project_id,
                "exp_type": "T",
                "target_no": "0001",
                "step_code": "A2",
                "title": "Amidation using Int-1",
            },
        )
        exp_b_id = exp_b_res.json()["experiment"]["id"]
        exp_b_code = exp_b_res.json()["experiment"]["exp_code"]
        self.assertEqual(exp_b_code, "CHI-T-0001-A2-014")
        save_b = self.client.put(
            f"/api/experiments/{exp_b_id}",
            headers=self._auth_header(ben_token),
            json={
                "reagents": [
                    {
                        "chemical_name": "Methyl Ester Int-1",
                        "role": "SM / Substrate",
                        "is_limiting": True,
                        "qty_value": 5.0,
                        "qty_unit": "g",
                        "mw": 200.0,
                        "source_type": "internal_exp",
                        "source_exp_id": exp_a_id,
                        "source_text": exp_a_code,
                    }
                ]
            },
        )
        self.assertEqual(save_b.status_code, 200)

        # Verify Alice's live material inventory ledger updated to Used: 5.0 g | Remaining: 5.0 g
        a_check = self.client.get(
            f"/api/experiments/{exp_a_id}",
            headers=self._auth_header(alice_token),
        ).json()
        self.assertEqual(a_check["inventory"]["used_qty_g"], 5.0)
        self.assertEqual(a_check["inventory"]["remaining_qty_g"], 5.0)
        self.assertEqual(a_check["inventory"]["usages"][0]["target_exp_code"], exp_b_code)

        # Cannot delete source experiment while used downstream -> 409 Conflict
        del_src = self.client.delete(
            f"/api/experiments/{exp_a_id}",
            headers=self._auth_header(alice_token),
        )
        self.assertEqual(del_src.status_code, 409)

        # Edit Ben's qty to 3500 mg (3.5 g) -> Alice's remaining becomes 6.5 g
        self.client.put(
            f"/api/experiments/{exp_b_id}",
            headers=self._auth_header(ben_token),
            json={
                "reagents": [
                    {
                        "chemical_name": "Methyl Ester Int-1",
                        "role": "SM / Substrate",
                        "is_limiting": True,
                        "qty_value": 3500.0,
                        "qty_unit": "mg",
                        "mw": 200.0,
                        "source_type": "internal_exp",
                        "source_exp_id": exp_a_id,
                        "source_text": exp_a_code,
                    }
                ]
            },
        )
        a_check2 = self.client.get(f"/api/experiments/{exp_a_id}", headers=self._auth_header(alice_token)).json()
        self.assertEqual(a_check2["inventory"]["used_qty_g"], 3.5)
        self.assertEqual(a_check2["inventory"]["remaining_qty_g"], 6.5)

        # Delete Ben's experiment -> Alice's remaining returns to 10.0 g
        self.assertEqual(self.client.delete(f"/api/experiments/{exp_b_id}", headers=self._auth_header(ben_token)).status_code, 200)
        a_check3 = self.client.get(f"/api/experiments/{exp_a_id}", headers=self._auth_header(alice_token)).json()
        self.assertEqual(a_check3["inventory"]["used_qty_g"], 0.0)
        self.assertEqual(a_check3["inventory"]["remaining_qty_g"], 10.0)

        # 9. Admin QC Review (without altering Alice's experimental data!)
        qc_res = self.client.post(
            f"/api/experiments/{exp_a_id}/qc-review",
            headers=self._auth_header(admin_token),
            json={"qc_status": "Approved", "qc_comment": "Data verified, NMR matches structure."},
        )
        self.assertEqual(qc_res.status_code, 200)
        self.assertEqual(qc_res.json()["experiment"]["qc_status"], "Approved")
        self.assertEqual(qc_res.json()["experiment"]["output_name"], "Methyl Ester Int-1")

        # 10. Upload scheme PNG, TLC photo, PDF appendix (checked), image appendix (checked), and unchecked file
        png_bytes = self._make_png_bytes()
        pdf_bytes = self._make_sample_pdf_bytes("1H NMR Spectrum Data")

        self.assertEqual(
            self.client.post(
                f"/api/experiments/{exp_a_id}/scheme-image",
                headers=self._auth_header(alice_token),
                files={"file": ("scheme.png", png_bytes, "image/png")},
            ).status_code,
            200,
        )
        self.assertEqual(
            self.client.post(
                f"/api/experiments/{exp_a_id}/tlc-photo",
                headers=self._auth_header(alice_token),
                files={"file": ("tlc.png", self._make_png_bytes((220, 220, 220)), "image/png")},
            ).status_code,
            200,
        )
        self.assertEqual(
            self.client.post(
                f"/api/experiments/{exp_a_id}/attachments",
                headers=self._auth_header(alice_token),
                files={"file": ("nmr_report.pdf", pdf_bytes, "application/pdf")},
                data={"label": "1H NMR Spectrum", "include_in_pdf": "true"},
            ).status_code,
            201,
        )
        self.assertEqual(
            self.client.post(
                f"/api/experiments/{exp_a_id}/attachments",
                headers=self._auth_header(alice_token),
                files={"file": ("lcms_trace.png", png_bytes, "image/png")},
                data={"label": "LCMS Trace", "include_in_pdf": "true"},
            ).status_code,
            201,
        )
        self.assertEqual(
            self.client.post(
                f"/api/experiments/{exp_a_id}/attachments",
                headers=self._auth_header(alice_token),
                files={"file": ("scratch.pdf", pdf_bytes, "application/pdf")},
                data={"label": "Excluded Scratch", "include_in_pdf": "false"},
            ).status_code,
            201,
        )

        # 11. Lazy PDF Export & Appendix Merging
        pdf_resp = self.client.get(
            f"/api/experiments/{exp_a_id}/export-pdf",
            headers=self._auth_header(alice_token),
        )
        self.assertEqual(pdf_resp.status_code, 200, pdf_resp.text)
        self.assertEqual(pdf_resp.headers["content-type"], "application/pdf")

        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(pdf_resp.content))
        all_text = "\n".join(page.extract_text() or "" for page in reader.pages)
        self.assertIn(exp_a_code, all_text)
        self.assertIn("Alice Rao", all_text)
        self.assertIn("Approved", all_text)
        self.assertIn("APPENDIX A", all_text)
        self.assertIn("1H NMR Spectrum", all_text)
        self.assertIn("APPENDIX B", all_text)
        self.assertIn("LCMS Trace", all_text)
        self.assertNotIn("Excluded Scratch", all_text)
        # Main report (>=1 page) + Appendix A divider (1) + NMR PDF (1) + Appendix B image page (1)
        self.assertGreaterEqual(len(reader.pages), 4)

        # 12. Admin Ownership Reassignment + Audit Log
        reassign = self.client.post(
            f"/api/experiments/{exp_a_id}/reassign",
            headers=self._auth_header(admin_token),
            json={"new_author_id": ben_id, "reason": "Alice on conference travel"},
        )
        self.assertEqual(reassign.status_code, 200)
        self.assertEqual(reassign.json()["experiment"]["author_id"], ben_id)
        actions = [a["action"] for a in reassign.json()["audit_log"]]
        self.assertIn("OWNERSHIP_REASSIGNED", actions)
        # Alice is now locked out (403), Ben can now edit (200)
        self.assertEqual(
            self.client.put(f"/api/experiments/{exp_a_id}", headers=self._auth_header(alice_token), json={"title": "x"}).status_code,
            403,
        )
        self.assertEqual(
            self.client.put(f"/api/experiments/{exp_a_id}", headers=self._auth_header(ben_token), json={"title": "Handover Complete"}).status_code,
            200,
        )

        # 13. Per-project LNB Backup Zip & Full System Backup Zip
        p_bak = self.client.get(f"/api/projects/{project_id}/backup", headers=self._auth_header(admin_token))
        self.assertEqual(p_bak.status_code, 200)
        with zipfile.ZipFile(io.BytesIO(p_bak.content)) as zf:
            names = zf.namelist()
            self.assertIn("project_data.json", names)
            bundle_json = json.loads(zf.read("project_data.json"))
            self.assertEqual(bundle_json["project"]["code_prefix"], "CHI")
            self.assertTrue(any(n.startswith("data/attachments/CHI/") for n in names))
            self.assertTrue(any(n.startswith("exports/CHI/") for n in names))

        f_bak = self.client.get("/api/backups/full", headers=self._auth_header(admin_token))
        self.assertEqual(f_bak.status_code, 200)
        with zipfile.ZipFile(io.BytesIO(f_bak.content)) as zf:
            self.assertIn("data/eln.db", zf.namelist())
            db_check_path = self.tmp_home / "restored_check.db"
            db_check_path.write_bytes(zf.read("data/eln.db"))
            c = sqlite3.connect(str(db_check_path))
            cnt = c.execute("SELECT COUNT(*) FROM experiments").fetchone()[0]
            c.close()
            self.assertEqual(cnt, 13)  # 12 parallel + 1 Alice INT (Ben's deleted)

        # 14. Autosave throttling check (?autosave=1 saves data without flooding audit_log)
        audit_before = len(
            self.client.get(f"/api/experiments/{exp_a_id}", headers=self._auth_header(ben_token)).json()["audit_log"]
        )
        as1 = self.client.put(
            f"/api/experiments/{exp_a_id}?autosave=1",
            headers=self._auth_header(ben_token),
            json={"observation": "Autosave tick 1"},
        )
        as2 = self.client.put(
            f"/api/experiments/{exp_a_id}?autosave=1",
            headers=self._auth_header(ben_token),
            json={"observation": "Autosave tick 2"},
        )
        self.assertEqual(as1.status_code, 200)
        self.assertEqual(as2.status_code, 200)
        self.assertEqual(as2.json()["experiment"]["observation"], "Autosave tick 2")
        audit_after = len(as2.json()["audit_log"])
        self.assertEqual(audit_after, audit_before)  # throttled because recent UPDATED exists

        # 15. TLC 2.5:1 + SM1/SM2/Co/RM mode validation
        tlc_2sm = self.client.put(
            f"/api/experiments/{exp_a_id}?autosave=1",
            headers=self._auth_header(ben_token),
            json={
                "tlc": {
                    "solvent_system": "30% EtOAc/Hexane",
                    "visualization": "UV 254 nm",
                    "spots": [
                        {"id": "s1", "lane": "SM1", "rf": 0.22, "intensity": "major", "color": "#1e293b", "label": "SM1"},
                        {"id": "s2", "lane": "SM2", "rf": 0.45, "intensity": "minor", "color": "#2563eb", "label": "SM2"},
                        {"id": "s3", "lane": "RM", "rf": 0.68, "intensity": "major", "color": "#4b991c", "label": "Product"},
                    ],
                    "notes": "Two starting materials tested.",
                }
            },
        )
        self.assertEqual(tlc_2sm.status_code, 200, tlc_2sm.text)
        pdf_2sm = self.client.get(
            f"/api/experiments/{exp_a_id}/export-pdf",
            headers=self._auth_header(ben_token),
        )
        self.assertEqual(pdf_2sm.status_code, 200, pdf_2sm.text)

        # 16. Host Windows ChemDraw clipboard paste endpoint (mocked so real clipboard untouched)
        from unittest.mock import patch
        from app.services.win_clipboard import ClipboardChemResult

        fake_clip = ClipboardChemResult(
            image_bytes=png_bytes,
            image_ext=".png",
            cd_bytes=b'<?xml version="1.0"?><CDXML></CDXML>',
            cd_ext=".cdxml",
            source_format="ChemDraw EMF Vector",
        )
        with patch("app.services.win_clipboard.read_chemdraw_clipboard", return_value=fake_clip):
            paste_res = self.client.post(
                f"/api/experiments/{exp_a_id}/paste-clipboard",
                headers=self._auth_header(ben_token),
            )
        self.assertEqual(paste_res.status_code, 200, paste_res.text)
        pdata = paste_res.json()
        self.assertEqual(pdata["source_format"], "ChemDraw EMF Vector")
        self.assertTrue(pdata["scheme_img_path"].endswith(".png"))
        self.assertTrue(pdata["scheme_cdxml_path"].endswith(".cdxml"))

        # Strict RBAC: non-owner cannot paste into locked experiment
        with patch("app.services.win_clipboard.read_chemdraw_clipboard", return_value=fake_clip):
            deny_paste = self.client.post(
                f"/api/experiments/{exp_a_id}/paste-clipboard",
                headers=self._auth_header(alice_token),
            )
        self.assertEqual(deny_paste.status_code, 403)

        # 17. Static UI & logo assets serve cleanly
        home = self.client.get("/")
        self.assertEqual(home.status_code, 200)
        self.assertIn("NATURALYN LABS ELN", home.text)
        self.assertEqual(self.client.get("/static/img/naturalyn-logo.png").status_code, 200)
        self.assertEqual(self.client.get("/static/img/naturalyn-mark.png").status_code, 200)

        # Confirm system info endpoint works
        sys_info = self.client.get("/api/system/info").json()
        self.assertEqual(sys_info["port"], 8765)
        self.assertEqual(sys_info["brand_name"], "NATURALYN LABS")
        self.assertTrue(sys_info["primary_url"].startswith("http://"))


if __name__ == "__main__":
    unittest.main()
