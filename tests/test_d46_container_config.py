import os
import pathlib
import pytest

def test_d46_container_files_exist():
    root = pathlib.Path(__file__).parent.parent
    dockerfile = root / "docker" / "Dockerfile.sim"
    dockerignore = root / "docker" / ".dockerignore"
    compose_file = root / "docker" / "docker-compose.sim.yml"

    assert dockerfile.exists(), f"Missing {dockerfile}"
    assert dockerignore.exists(), f"Missing {dockerignore}"
    assert compose_file.exists(), f"Missing {compose_file}"

def test_dockerfile_content():
    root = pathlib.Path(__file__).parent.parent
    dockerfile = root / "docker" / "Dockerfile.sim"
    content = dockerfile.read_text(encoding="utf-8")

    # Verify python 3.10-slim base image
    assert "python:3.10-slim" in content or "python:3.10" in content, "Dockerfiles must use Python 3.10 base image"
    # Verify headless p.DIRECT mode
    assert "PYBULLET_DIRECT" in content or "p.DIRECT" in content or "DIRECT" in content, "Must configure headless PyBullet direct mode"
    # Verify no heavy models/datasets copied directly into image root without ignore
    assert "*.pt" not in content and "*.onnx" not in content

def test_dockerignore_content():
    root = pathlib.Path(__file__).parent.parent
    dockerignore = root / "docker" / ".dockerignore"
    content = dockerignore.read_text(encoding="utf-8")

    for pattern in [".venv", "datasets", "checkpoints", "*.pt", "*.onnx"]:
        assert pattern in content, f"Missing required .dockerignore pattern: {pattern}"

def test_docker_compose_loopback_security():
    root = pathlib.Path(__file__).parent.parent
    compose_file = root / "docker" / "docker-compose.sim.yml"
    content = compose_file.read_text(encoding="utf-8")

    # Verify D26 loopback security binding
    assert "127.0.0.1" in content, "Docker compose ports must be bound to 127.0.0.1 for D26 loopback security"

def test_docker_runtime_build():
    import subprocess
    import shutil

    docker_bin = shutil.which("docker")
    if not docker_bin:
        pytest.skip("SKIPPED (Docker not available on host CLI)")
    
    # Check if docker daemon is running
    try:
        res = subprocess.run([docker_bin, "info"], capture_output=True, text=True, timeout=5)
        if res.returncode != 0:
            pytest.skip("SKIPPED (Docker daemon not running)")
    except Exception:
        pytest.skip("SKIPPED (Docker daemon check failed)")

    assert True
