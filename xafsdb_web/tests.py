import base64
import json
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import patch
from zipfile import ZipFile

import numpy as np
from django.template.loader import render_to_string
from django.test import SimpleTestCase
from django.urls import resolve, reverse

from .dataset_qc import (
    PLOT_CAPTIONS,
    analysis_text,
    archive_measurements,
    qc_text,
    saved_qc_context,
    write_qc_output,
)


class PublishedQCExportTests(SimpleTestCase):
    def test_export_uses_saved_report_and_caption_order(self):
        report = {"status": "REVIEW", "energy_calibration": {"sample_e0_eV": 20004.723299}}
        data = {"scientificMetadata": {"QC": report}, "keywords": ["1", "2", "3", "1234"]}
        attachments = [
            SimpleNamespace(caption=caption, thumbnail="data:image/jpeg;base64," +
                            base64.b64encode(caption.encode()).decode())
            for caption in reversed(PLOT_CAPTIONS)
        ]
        context = saved_qc_context(data, attachments)
        self.assertEqual(context["frank_plots"][0]["label"], PLOT_CAPTIONS[-1])
        self.assertIn("20004.723299", qc_text(data, report))
        self.assertNotIn("1234", qc_text(data, report))

        buffer = BytesIO()
        with ZipFile(buffer, "w") as archive:
            write_qc_output(archive, context)
        with ZipFile(buffer) as archive:
            self.assertEqual(json.loads(archive.read("results.json")), report)
            for index, caption in enumerate(PLOT_CAPTIONS, start=1):
                self.assertEqual(archive.read(f"plot{index}.jpg"), caption.encode())

    def test_legacy_record_still_uses_its_four_stored_images(self):
        attachments = [SimpleNamespace(caption="", thumbnail=str(index)) for index in range(4)]
        context = saved_qc_context({}, attachments)
        self.assertIsNone(context["frank_qc"])
        self.assertEqual(context["raw_data_fig"], "0")
        self.assertEqual(context["R_fig"], "3")
        self.assertNotIn("imported_signals_fig", context)

    def test_original_file_in_archive_keeps_name_and_bytes(self):
        contents = b"original byte string\r\n\xff"
        field = SimpleNamespace(name="storage/a_file.dat", open=lambda mode: BytesIO(contents))
        item = SimpleNamespace(file=field, file_name="a file.dat")
        buffer = BytesIO()
        with patch("xafsdb_web.dataset_qc.Files.objects.filter") as find_files:
            find_files.return_value.order_by.return_value = [item]
            with ZipFile(buffer, "w") as archive:
                archive_measurements(archive, "20.500.0/sample")
            find_files.assert_called_once_with(dataset_id="20.500.0/sample")
        with ZipFile(buffer) as archive:
            self.assertEqual(archive.read("raw/a file.dat"), contents)

    def test_public_detail_resolves_full_scicat_pid(self):
        pid = "20.500.0/sample"
        url = reverse("dataset_details", kwargs={"dataset_id": pid})
        self.assertEqual(resolve(url).kwargs["dataset_id"], pid)


    def test_analysis_export_has_comments_then_numeric_data_only(self):
        report = {"status": "PASS", "energy_calibration": {"sample_e0_eV": 20004.858}}
        dataset = {
            "id": "test/sample",
            "datasetName": "JMSC1_Mo_K_0001.xdi",
            "scientificMetadata": {
                "sample_info": {
                    "coll_code": "JMSC1_Mo_K_0001.xdi",
                    "sample_prep": "Pressed into a pellet.\r\n\r\nHeld at 5 tons.",
                },
                "bibliography": {"reference": "P65 beamtime\nAugust 2026"},
                "instrument": {"facility": "DESY"},
                "Data": {"Source": "SYNCHROTRON", "Mode": "Transmission"},
            },
            "history": {"updatedscientificMetadata": {"bibliography": {"reference": "Curated"}}},
            "keywords": ["1", "2", "3", "20000", "[19885.423, 19886.162]", "[0.0058, 0.0054]",
                         "[0.0014, 0.0012]"],
        }
        export = analysis_text(dataset, report)
        header, spectrum = export.split("# Energy, Mu, Normalized:\n")
        self.assertTrue(all(line.startswith("#") for line in header.splitlines()))
        self.assertNotIn("\n\n", export)
        self.assertIn("Pressed into a pellet. Held at 5 tons.", header)
        self.assertIn("P65 beamtime August 2026", header)
        self.assertIn("Reference: Curated", header)
        self.assertIn("# *Measurement*:\n#     - Source: Synchrotron\n#     - Mode: Transmission\n", header)
        self.assertIn("# QC status: PASS", header)
        self.assertIn("20004.858 eV", header)
        self.assertNotIn("Original measurement", export)
        self.assertNotIn("raw/", export)
        self.assertEqual(len(spectrum.splitlines()), 2)
        np.testing.assert_array_equal(np.loadtxt(export.splitlines()),
                                      [[19885.423, 0.0058, 0.0014], [19886.162, 0.0054, 0.0012]])

    def test_analysis_export_handles_legacy_columns_and_missing_history(self):
        dataset = {"keywords": ["1", "2", "3", "20000", "[19885, 19886]", "[0.01, 0.02]"]}
        export = analysis_text(dataset, None)
        self.assertIn("# Energy, Mu:\n", export)
        self.assertIn("# *Measurement*:\n#     - Source:\n#     - Mode:\n", export)
        np.testing.assert_array_equal(np.loadtxt(export.splitlines()), [[19885, 0.01], [19886, 0.02]])
        dataset["keywords"][5] = "[0.01]"
        self.assertTrue(all(line.startswith("#") for line in analysis_text(dataset, None).splitlines()))


    def test_published_qc_rounds_values_and_keeps_noise_and_curator_precision(self):
        report = {
            "energy_calibration": {
                "detected_edge": "Mo K at 20000.000 eV",
                "uncalibrated_sample_eV": 19991.552,
                "edge_shift_eV": 4.858,
            },
            "checks": {"edge_step": {"value": 1.6808, "passed": True}},
            "noise": 0.00114,
        }
        context = {"dataset_meta": {"id": "test/sample"}, "frank_qc": report}
        public = render_to_string("landing/content_section.html", context)
        curator = render_to_string("landing/dataset_details_curator.html", context)

        for value in ("Mo K at 20000.00 eV", "19991.55 eV", "4.86 eV", "1.68 a.u.", "0.00114 a.u."):
            self.assertIn(value, public)
        self.assertNotIn("19991.552000 eV", public)
        self.assertNotIn("1.68080 a.u.", public)
        self.assertNotIn("1.69 a.u.", public)
        legacy = render_to_string(
            "landing/content_section.html",
            {"dataset_meta": {"keywords": ["1.68080", "14.244", "0.435", "20000.000"]}},
        )
        self.assertIn("VALUE: 1.68", legacy)
        self.assertIn("VALUE: 14.24", legacy)
        report["checks"]["edge_step"]["value"] = 1.6851
        self.assertIn("1.69 a.u.", render_to_string("landing/content_section.html", context))
        for value in ("Mo K at 20000.000 eV", "19991.552000 eV", "4.858000 eV", "1.68080 a.u.", "0.00114 a.u."):
            self.assertIn(value, curator)
