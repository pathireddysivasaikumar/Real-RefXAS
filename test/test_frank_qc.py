import hashlib
from pathlib import Path

import matplotlib
import numpy as np
import pytest

matplotlib.use("Agg")

from plugins.frank_preview import CRITERIA, analyze_qc
from quality_control.quality_check import CheckQuality

EXAMPLES = Path(__file__).resolve().parents[1] / "quality_control" / "example data" / "SYNCHROTRON"


@pytest.fixture(scope="module")
def slri_report():
    return analyze_qc(EXAMPLES / "Cu foil Cu K SLRI")[2]


def test_elettra_cu2o_reports_calibration_and_source_fingerprint():
    path = EXAMPLES / "Cu2O Cu K Elettra.txt"
    _, _, report = analyze_qc(path)
    calibration = report["energy_calibration"]

    assert report["input_sha256"] == hashlib.sha256(path.read_bytes()).hexdigest()
    assert calibration["detected_edge"] == "Cu K at 8979.000 eV"
    assert calibration["reference_e0_eV"] == pytest.approx(8979)
    assert calibration["sample_e0_eV"] - calibration["reference_e0_eV"] == pytest.approx(
        calibration["edge_shift_eV"]
    )


def test_slri_report_distinguishes_scan_start_and_near_edge_sampling(slri_report):
    sampling = slri_report["energy_sampling"]
    assert sampling["first_interval"] == pytest.approx(9.93)
    assert sampling["near_edge_median_interval"] == pytest.approx(0.30, abs=0.03)


@pytest.mark.xfail(
    strict=True,
    raises=AssertionError,
    reason="SLRI meets the near-edge spacing range, but the QC rule checks the first interval.",
)
def test_slri_energy_spacing_check_should_accept_near_edge_sampling(slri_report):
    assert slri_report["checks"]["energy_resolution"]["passed"]


@pytest.mark.parametrize(
    ("file", "element", "edge", "reference_e0", "sample_e0", "points"),
    [
        ("Mo_foil Mo K ROCK Soleil.txt", "Mo", "K", 20000.0, 20000.0, 751),
        ("not_yet_working/ESRF_052022_01_RT_EXAFS.h5", "Pt", "L3", 11564.0, 11564.929624, 2319),
    ],
)
def test_automatic_qc_preserves_rock_and_esrf_baseline(
    file, element, edge, reference_e0, sample_e0, points
):
    qc, _, report = analyze_qc(EXAMPLES / file)

    assert qc.data.element_n_edge == (element, edge)
    assert report["status"] == "REVIEW"
    assert report["n_pts"] == points
    assert report["energy_calibration"]["reference_e0_eV"] == pytest.approx(reference_e0, rel=0, abs=1e-6)
    assert report["energy_calibration"]["sample_e0_eV"] == pytest.approx(sample_e0, rel=0, abs=1e-6)

@pytest.mark.parametrize("take_first", [True, False])
def test_edge_detection_ignores_close_spaced_scan_end_spikes(take_first):
    scan = np.arange(6962., 7912., 0.4)
    signal = 0.5 * (1 + np.tanh((scan - 7120.) / 2))
    tail = scan[-1] + np.arange(1, 11) * 0.0004
    energy = np.r_[scan, tail]
    sample = np.r_[signal, 1 + np.array([0, .018, .016, .009, .025, .02, .028, .021, .027, .02])]

    qc = CheckQuality(CRITERIA)
    assert qc.find_e0(energy, sample, take_first=take_first) == pytest.approx(7120., abs=0.4, rel=0)
