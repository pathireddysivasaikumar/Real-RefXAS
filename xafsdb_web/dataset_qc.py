"""Present and export the QC output saved with a dataset."""
import base64
import json
import logging
from pathlib import Path
from shutil import copyfileobj

from plugins.frank_preview import IMPORTED_PLOT, QC_PLOTS, QC_PLOT_LABELS

from .models import Files

logger = logging.getLogger(__name__)
PLOT_KEYS = ("raw_data_fig", "normalized_data_fig", "k_fig", "R_fig", "imported_signals_fig")
PLOT_CAPTIONS = (*(caption for _, caption in QC_PLOTS), IMPORTED_PLOT)
BINARY_SUFFIXES = {".h5", ".hdf", ".hdf5", ".nxs"}


def saved_qc_context(dataset, attachments):
    report = (dataset.get("scientificMetadata") or {}).get("QC")
    if report:
        thumbnails = {item.caption: item.thumbnail for item in attachments}
        images = [thumbnails.get(caption) for caption in PLOT_CAPTIONS]
        plots = [
            {"label": QC_PLOT_LABELS.get(caption, caption), "url": thumbnails.get(caption)}
            for caption in (IMPORTED_PLOT, *PLOT_CAPTIONS[:-1])
        ]
    else:
        images = [item.thumbnail for item in attachments[:4]]
        plots = []
    return {**dict(zip(PLOT_KEYS, images)), "frank_qc": report, "frank_plots": plots}


def write_qc_output(archive, context):
    report = context["frank_qc"]
    if report:
        archive.writestr("results.json", json.dumps(report, indent=2, ensure_ascii=False))
    for index, key in enumerate(PLOT_KEYS, start=1):
        plot = context.get(key)
        if plot:
            archive.writestr(f"plot{index}.jpg", base64.b64decode(plot.split(",", 1)[1]))


def archive_measurements(archive, dataset_id, *, include_text=False):
    descriptions = []
    used_names = set()
    for item in Files.objects.filter(dataset_id=dataset_id).order_by("pk"):
        if not item.file:
            continue
        filename = Path((item.file_name or item.file.name).replace(chr(92), "/")).name
        archive_name = f"raw/{filename}"
        number = 2
        while archive_name.casefold() in used_names:
            archive_name = f"raw/{number}_{filename}"
            number += 1
        try:
            with item.file.open("rb") as measurement, archive.open(archive_name, "w") as original:
                copyfileobj(measurement, original)
        except FileNotFoundError:
            logger.warning("Original measurement missing for dataset %s: %s", dataset_id, filename)
            continue
        used_names.add(archive_name.casefold())
        descriptions.append(f"Original measurement: {archive_name}")
        if include_text and Path(filename).suffix.lower() not in BINARY_SUFFIXES:
            with item.file.open("rb") as measurement:
                descriptions.append(f"Content of {item.file_name}:\n" +
                                    measurement.read().decode("utf-8", errors="replace"))
    return "\n".join(descriptions) if descriptions else "Original measurement unavailable."


def qc_text(dataset, report):
    if not report:
        labels = ("Edge step", "K-max", "Energy resolution", "Edge energy")
        keywords = dataset.get("keywords") or []
        return "\n".join(f"{label}: {keywords[index] if index < len(keywords) else 'N/A'}"
                         for index, label in enumerate(labels))

    calibration = report.get("energy_calibration") or {}
    checks = report.get("checks") or {}
    labels = (
        ("Detected absorption edge", "detected_edge", ""),
        ("Uncalibrated sample edge", "uncalibrated_sample_eV", " eV"),
        ("Uncalibrated reference edge", "uncalibrated_reference_eV", " eV"),
        ("Spectrometer energy shift", "spectrometer_shift_eV", " eV"),
        ("Calibrated reference E₀", "reference_e0_eV", " eV"),
        ("Calibrated sample E₀", "sample_e0_eV", " eV"),
        ("Sample − reference edge shift", "edge_shift_eV", " eV"),
    )
    lines = [f"QC status: {report.get('status', 'N/A')}"]
    for label, key, unit in labels:
        if calibration.get(key) is not None:
            lines.append(f"{label}: {calibration[key]}{unit}")
    for label, key, unit in (
        ("Edge step", "edge_step", "a.u."),
        ("First interval after preprocessing", "energy_resolution", "eV"),
        ("Available k endpoint", "k_max", "Å⁻¹"),
    ):
        if key in checks:
            verdict = "PASS" if checks[key]["passed"] else "REVIEW"
            lines.append(f"{label}: {checks[key]['value']} {unit} ({verdict})")
    return "\n".join(lines)
