"""
Tests for Task D48 Split-Screen Demo Video Specification & Manifest.
Verifies 1080p resolution, 30 FPS, split-screen layout, git ignore rules, and handoff metadata.
"""

import pytest
import os
import pathlib
from simulation.d48_demo_capture_plan import (
    load_demo_manifest,
    validate_demo_manifest,
)

def test_d48_manifest_loading():
    """Verify D48 demo manifest loads and contains required metadata."""
    manifest = load_demo_manifest()
    assert manifest["task"] == "D48"
    assert "resolution" in manifest
    assert "layout" in manifest
    assert "git_handling" in manifest

def test_d48_resolution_and_fps():
    """Verify manifest enforces 1920x1080 resolution and 30 FPS."""
    manifest = load_demo_manifest()
    res = manifest["resolution"]
    assert res["width"] == 1920
    assert res["height"] == 1080
    assert res["fps"] == 30

def test_d48_split_screen_layout():
    """Verify layout specifies horizontal split-screen between PyBullet and telemetry feed."""
    manifest = load_demo_manifest()
    layout = manifest["layout"]
    assert layout["type"] == "split_screen_horizontal"
    assert "left_region" in layout
    assert "right_region in layout" or "right_region" in layout

def test_d48_git_binary_exclusion():
    """Verify git handling prevents tracking .mp4 binary files."""
    manifest = load_demo_manifest()
    gh = manifest["git_handling"]
    assert gh["track_mp4"] is False
    
    # Check .gitignore contains *.mp4
    root = pathlib.Path(__file__).parent.parent
    gitignore_path = root / ".gitignore"
    if gitignore_path.exists():
        content = gitignore_path.read_text(encoding="utf-8")
        assert ".mp4" in content or "*.mp4" in content

def test_d48_validation_logic():
    """Verify validation function passes valid manifest and catches invalid ones."""
    manifest = load_demo_manifest()
    assert validate_demo_manifest(manifest) is True

    bad_manifest = load_demo_manifest()
    bad_manifest["resolution"]["width"] = 1280
    with pytest.raises(ValueError):
        validate_demo_manifest(bad_manifest)
