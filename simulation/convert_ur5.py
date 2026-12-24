"""Convert the pinned Universal Robots UR5 xacro description for PyBullet."""

from __future__ import annotations

import shutil
import sys
import types
from pathlib import Path

import xacro


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / ".codex" / "ur_description_source"
DESTINATION = ROOT / "simulation" / "assets" / "ur5"


def main() -> None:
    packages = types.ModuleType("ament_index_python.packages")
    setattr(packages, "get_package_share_directory", lambda package: str(SOURCE))
    package = types.ModuleType("ament_index_python")
    setattr(package, "packages", packages)
    sys.modules["ament_index_python"] = package
    sys.modules["ament_index_python.packages"] = packages

    mesh_source = SOURCE / "meshes" / "ur5"
    mesh_destination = DESTINATION / "meshes" / "ur5"
    shutil.copytree(mesh_source, mesh_destination, dirs_exist_ok=True)

    document = xacro.process_file(
        str(SOURCE / "urdf" / "ur.urdf.xacro"),
        mappings={"name": "tracesort_ur5", "ur_type": "ur5"},
    )
    if document is None:
        raise RuntimeError("xacro did not produce a URDF document")
    description = document.toxml()
    description = description.replace(
        "package://ur_description/meshes/", "meshes/"
    )
    (DESTINATION / "ur5.urdf").write_text(description, encoding="utf-8")


if __name__ == "__main__":
    main()
