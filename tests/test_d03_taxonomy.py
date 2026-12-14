import pytest

from simulation.dataset_split import TARGET_CLASSES
from simulation.obb_converter import TACO_CATEGORY_TO_STREAM
from simulation.taxonomy import (
    LABEL_TO_STREAM,
    MIN_PICK_CONFIDENCE,
    OPERATIONAL_STREAMS,
    STREAM_NAMES,
    TARGET_BINS,
    TARGET_CLASS_TO_STREAM,
    OperationalStream,
    classify_label,
)


@pytest.mark.parametrize(
    ("label", "stream", "target_bin"),
    [
        ("Bottle", OperationalStream.RIGID_PLASTICS, 1),
        ("Plastic bottle", OperationalStream.RIGID_PLASTICS, 1),
        ("Plastic container", OperationalStream.RIGID_PLASTICS, 1),
        ("Plastic film", OperationalStream.SOFT_PLASTICS, 2),
        ("Wrapper", OperationalStream.SOFT_PLASTICS, 2),
        ("Plastic bag - wrapper", OperationalStream.SOFT_PLASTICS, 2),
        ("Carton", OperationalStream.CARDBOARD_PAPER, 3),
        ("Paper", OperationalStream.CARDBOARD_PAPER, 3),
        ("Can", OperationalStream.METALS, 4),
        ("Metal bottle cap", OperationalStream.METALS, 4),
        ("Aluminium foil", OperationalStream.METALS, 4),
    ],
)
def test_canonical_target_classes_route_to_the_v34_stream_and_bin(
    label: str, stream: OperationalStream, target_bin: int
) -> None:
    assert classify_label(label, 0.9) is stream
    assert TARGET_BINS[stream] == target_bin


def test_operational_stream_ids_and_names_match_v34_contract() -> None:
    assert [stream.value for stream in OPERATIONAL_STREAMS] == [0, 1, 2, 3, 4]
    assert STREAM_NAMES == {
        OperationalStream.RESIDUE: "Residue",
        OperationalStream.RIGID_PLASTICS: "Rigid Plastic",
        OperationalStream.SOFT_PLASTICS: "Soft Plastic",
        OperationalStream.CARDBOARD_PAPER: "Cardboard/Paper",
        OperationalStream.METALS: "Metal",
    }
    assert set(LABEL_TO_STREAM.values()) == set(OPERATIONAL_STREAMS)


@pytest.mark.parametrize(
    "label",
    [
        "Broken glass",
        "Cigarette",
        "Other litter",
        "Other plastic",
        "Glass bottle",
    ],
)
def test_residue_labels_bypass_all_physical_bins(label: str) -> None:
    stream = classify_label(label, 0.9)
    assert stream is OperationalStream.RESIDUE
    assert TARGET_BINS[stream] is None


def test_all_taco_categories_and_target_classes_use_obb_mapping() -> None:
    assert len(TACO_CATEGORY_TO_STREAM) == 60
    assert set(TARGET_CLASS_TO_STREAM) == set(TARGET_CLASSES)
    assert len(TARGET_CLASS_TO_STREAM) == 18
    for category, stream in TACO_CATEGORY_TO_STREAM.items():
        assert classify_label(category, 0.9) is stream
    for target, stream in TARGET_CLASS_TO_STREAM.items():
        assert classify_label(target, 0.9) is stream


def test_confidence_below_055_bypasses_and_boundary_is_inclusive() -> None:
    assert MIN_PICK_CONFIDENCE == 0.55
    assert classify_label("Bottle", 0.549999) is None
    assert classify_label("Bottle", 0.55) is OperationalStream.RIGID_PLASTICS


def test_unknown_label_defaults_to_residue_and_confidence_is_validated() -> None:
    assert classify_label("unrecognized item", 0.9) is OperationalStream.RESIDUE
    for confidence in (-0.01, 1.01, float("nan")):
        with pytest.raises(ValueError, match="confidence"):
            classify_label("Bottle", confidence)
