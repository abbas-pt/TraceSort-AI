"""Regression tests for the pinned UR5 xacro conversion entry point."""

from __future__ import annotations

import importlib
import sys
import types

import pytest

def test_xacro_converter_rejects_missing_document_without_serializing(
    tmp_path, monkeypatch
):
    xacro_stub = types.ModuleType("xacro")
    setattr(xacro_stub, "process_file", lambda *a, **k: None)
    monkeypatch.setitem(sys.modules, "xacro", xacro_stub)
    sys.modules.pop("simulation.convert_ur5", None)
    convert_ur5 = importlib.import_module("simulation.convert_ur5")

    source = tmp_path / "source"
    (source / "meshes" / "ur5").mkdir(parents=True)
    destination = tmp_path / "destination"
    monkeypatch.setattr(convert_ur5, "SOURCE", source)
    monkeypatch.setattr(convert_ur5, "DESTINATION", destination)

    calls = []
    monkeypatch.setattr(convert_ur5.xacro, "process_file", lambda *a, **k: calls.append((a, k)))
    monkeypatch.setitem(
        sys.modules,
        "ament_index_python",
        types.ModuleType("ament_index_python-test-placeholder"),
    )
    monkeypatch.setitem(
        sys.modules,
        "ament_index_python.packages",
        types.ModuleType("ament_index_python.packages-test-placeholder"),
    )
    try:
        with pytest.raises(RuntimeError, match="did not produce a URDF document"):
            convert_ur5.main()
        assert len(calls) == 1
        package = sys.modules["ament_index_python"]
        packages = sys.modules["ament_index_python.packages"]
        assert getattr(packages, "get_package_share_directory")("ur_description") == str(source)
        assert getattr(package, "packages") is packages
        assert not (destination / "ur5.urdf").exists()
    finally:
        sys.modules.pop("simulation.convert_ur5", None)
