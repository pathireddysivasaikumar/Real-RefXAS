import base64
import json
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import patch
from zipfile import ZipFile

from django.test import SimpleTestCase
from django.urls import resolve, reverse

from .dataset_qc import PLOT_CAPTIONS, archive_measurements, qc_text, saved_qc_context, write_qc_output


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
                description = archive_measurements(archive, "20.500.0/sample")
            find_files.assert_called_once_with(dataset_id="20.500.0/sample")
        with ZipFile(buffer) as archive:
            self.assertEqual(archive.read("raw/a file.dat"), contents)
        self.assertEqual(description, "Original measurement: raw/a file.dat")

    def test_public_detail_resolves_full_scicat_pid(self):
        pid = "20.500.0/sample"
        url = reverse("dataset_details", kwargs={"dataset_id": pid})
        self.assertEqual(resolve(url).kwargs["dataset_id"], pid)
