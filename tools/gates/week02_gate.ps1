# Full Gate 2 script. Any failure makes the week incomplete (Rules 26/27).
Set-Location -LiteralPath "D:\Machine learning\TraceSort\Main project"
$env:PYTHONPATH = ""
$py = ".\.venv\Scripts\python.exe"
$fail = 0

if ((git branch --show-current) -ne "Reza") {
    $fail = 1
    Write-Host "FAIL: not on Reza"
    Write-Host "BRANCH_EXIT=1"
} else {
    Write-Host "BRANCH_EXIT=0"
}

& $py -m pytest -m "gate or week2" -q --tb=short
Write-Host "PYTEST_EXIT=$LASTEXITCODE"
if ($LASTEXITCODE -ne 0) { $fail = 1 }

& $py -m ruff check backend tools tests
Write-Host "RUFF_EXIT=$LASTEXITCODE"
if ($LASTEXITCODE -ne 0) { $fail = 1 }

& $py -m bandit -q -r backend tools
Write-Host "BANDIT_EXIT=$LASTEXITCODE"
if ($LASTEXITCODE -ne 0) { $fail = 1 }

# IPC roundtrip timing check against mock simulator
& $py -c "
import asyncio
import time
from tools.simulator.mock_simulator import MockSimulator

async def test_roundtrip():
    sim = MockSimulator()
    command = {
        'schema_version': '3.1',
        'command_id': 'cmd_test',
        'track_id': 1,
        'action': 'PICK_AND_PLACE',
        'target_bin': 1,
        'grasp_position_mm': {'x': 100.0, 'y': 0.0, 'z': 50.0},
        'grasp_normal': {'nx': 0.0, 'ny': 0.0, 'nz': 1.0},
        'grasp_score': 0.9,
        'trigger_timestamp_ms': 1733050000000,
        'ttg_ms': 300,
    }
    # Warmup
    for _ in range(10):
        sim.process_command(command)
    # Timed run
    start = time.perf_counter()
    for _ in range(100):
        sim.process_command(command)
    end = time.perf_counter()
    avg_ms = (end - start) / 100 * 1000
    print(f'Mock simulator roundtrip: {avg_ms:.3f} ms (avg over 100)')
    return avg_ms < 100  # Must be under 100ms per Appendix I.5

result = asyncio.run(test_roundtrip())
exit(0 if result else 1)
"
Write-Host "TIMING_EXIT=$LASTEXITCODE"
if ($LASTEXITCODE -ne 0) { $fail = 1 }

if ($fail -ne 0) {
    Write-Host "GATE_EXIT=1"
    Write-Host "GATE 2: RED"
    exit 1
}
Write-Host "GATE_EXIT=0"
Write-Host "GATE 2: GREEN"
exit 0
