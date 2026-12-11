"""Present and export the QC output saved with a dataset."""
import base64
import json
import logging
import math
from datetime import datetime, timezone
from pathlib import Path
from shutil import copyfileobj

from plugins.frank_preview import IMPORTED_PLOT, QC_PLOTS, QC_PLOT_LABELS

from .models import Files
from .utils import snake_case_to_title_case

logger = logging.getLogger(__name__)
PLOT_KEYS = ("raw_data_fig", "normalized_data_fig", "k_fig", "R_fig", "imported_signals_fig")
PLOT_CAPTIONS = (*(caption for _, caption in QC_PLOTS), IMPORTED_PLOT)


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


def archive_measurements(archive, dataset_id):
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


def _metadata_fields(fields):
    for key, value in (fields or {}).items():
        value = " ".join(line.strip() for line in str(value).splitlines() if line.strip())
        yield f"    - {snake_case_to_title_case(key)}: {value}".rstrip()


def _spectrum_column(keywords, index):
    if index >= len(keywords):
        return []
    try:
        values = json.loads(keywords[index])
    except (TypeError, ValueError):
        return []
    if isinstance(values, list) and all(type(value) in (int, float) and math.isfinite(value) for value in values):
        return values
    return []


def analysis_text(dataset, report):
    """Write a contiguous comment header followed by the stored numeric spectrum."""
    metadata = dataset.get("scientificMetadata") or {}
    history = dataset.get("history") or []
    if isinstance(history, dict):
        history = [history]
    updates = next((entry["updatedscientificMetadata"] for entry in history
                    if isinstance(entry, dict) and entry.get("updatedscientificMetadata")), {})
    header = [
        "This file is provided by *RefXAS* database under DAPHNE4NFDI.",
        "For more information, go to http://xafsdb.ddns.net",
        "or contact: paripsa@uni-wuppertal.de",
        f"Download: {datetime.now(timezone.utc):%m/%d/%Y %H:%M:%S UTC}",
    ]
    divider = "-" * 52
    header.extend(("*Sample Info*:", *_metadata_fields({
        "id": dataset.get("id", "N/A"),
        "dataset_name": dataset.get("datasetName", "N/A"),
        **(metadata.get("sample_info") or {}),
    }), divider))
    measurement = metadata.get("Data") or {}
    header.extend(("*Measurement*:", *_metadata_fields({
        "source": str(measurement.get("Source") or "").capitalize(),
        "mode": measurement.get("Mode") or "",
    }), divider))
    header.extend(("*Bibliography*:", *_metadata_fields({
        "contact_person": dataset.get("owner", "N/A"),
        "institute": dataset.get("ownerGroup", "N/A"),
        "contact_email": dataset.get("contactEmail", "N/A"),
        **(metadata.get("bibliography") or {}),
    }), divider))
    header.extend(("*Instrument*:", *_metadata_fields(metadata.get("instrument")), divider))
    header.extend(("*Results quality control*:", *qc_text(dataset, report).splitlines(), divider))
    header.extend(("*Update / Verification Info*:", "(The following entries have been altered)"))
    for section in ("sample_info", "bibliography", "instrument"):
        header.extend(_metadata_fields({key: value for key, value in (updates.get(section) or {}).items()
                                        if value not in (None, "")}))
    header.extend((*_metadata_fields({"updated_by": dataset.get("updatedBy", "N/A")}), divider, "*Data*:"))

    keywords = dataset.get("keywords") or []
    energy = _spectrum_column(keywords, 4)
    mu = _spectrum_column(keywords, 5)
    normalized = _spectrum_column(keywords, 6)
    if energy and len(energy) == len(mu):
        columns = (energy, mu)
        labels = "Energy, Mu:"
        if len(normalized) == len(energy):
            columns += (normalized,)
            labels = "Energy, Mu, Normalized:"
        header.append(labels)
        rows = (" ".join(map(str, row)) for row in zip(*columns))
    else:
        header.append("Stored spectrum unavailable.")
        rows = ()
    comments = (f"# {line}" for entry in header for line in entry.splitlines() if line.strip())
    return "\n".join((*comments, *rows)) + "\n"
