# Full Gate 3 script, Reza workstream only.
# Reza-side checks must pass. Abbas-owned criteria without inputs must be BLOCKED.
# No temp files are written; all output is captured in memory. Never push.
Set-Location -LiteralPath "D:\Machine learning\TraceSort\Main project"
$env:PYTHONPATH = ""
$py = ".\.venv\Scripts\python.exe"
$fail = 0

function Get-CollectedCount {
    param([string[]] $Lines)
    $total = 0
    foreach ($line in $Lines) {
        if ($line -match ':\s*(\d+)\s*$') { $total += [int]$Matches[1] }
    }
    return $total
}

if ((git branch --show-current) -ne "Reza") {
    $fail = 1
    Write-Host "FAIL: not on Reza"
    Write-Host "BRANCH_EXIT=1"
} else {
    Write-Host "BRANCH_EXIT=0"
}

# Full collection
$full = & $py -m pytest --collect-only -q 2>&1
$fullExit = $LASTEXITCODE
$full | ForEach-Object { Write-Host $_ }
Write-Host "FULL_COLLECT_EXIT=$fullExit"
if ($fullExit -ne 0) { $fail = 1 }

# Week 2 collection must stay exactly 25 (16 Week 1 + 9 Week 2)
$w2 = & $py -m pytest -m "gate or week2" --collect-only -q 2>&1
$w2Exit = $LASTEXITCODE
$w2 | ForEach-Object { Write-Host $_ }
$w2Count = Get-CollectedCount -Lines $w2
Write-Host "WEEK2_COLLECT_COUNT=$w2Count"
Write-Host "WEEK2_COLLECT_EXIT=$w2Exit"
if ($w2Exit -ne 0) { $fail = 1 }
if ($w2Count -ne 25) {
    Write-Host "FAIL: Week 2 collection is $w2Count nodes, expected 25"
    $fail = 1
}

# Week 3 collection must be non-empty
$w3 = & $py -m pytest -m "week3" --collect-only -q 2>&1
$w3Exit = $LASTEXITCODE
$w3 | ForEach-Object { Write-Host $_ }
$w3Count = Get-CollectedCount -Lines $w3
Write-Host "WEEK3_COLLECT_COUNT=$w3Count"
Write-Host "WEEK3_COLLECT_EXIT=$w3Exit"
if ($w3Exit -ne 0) {
    Write-Host "FAIL: Week 3 collection command failed"
    $fail = 1
}
if ($w3Count -le 0) {
    Write-Host "FAIL: Week 3 collection is empty"
    $fail = 1
}

# Cumulative regression
& $py -m pytest -m "gate or week2 or week3" -q --tb=short
Write-Host "PYTEST_EXIT=$LASTEXITCODE"
if ($LASTEXITCODE -ne 0) { $fail = 1 }

# Week 2 gate expression must still pass on its own
& $py -m pytest -m "gate or week2" -q --tb=short
Write-Host "WEEK2_PYTEST_EXIT=$LASTEXITCODE"
if ($LASTEXITCODE -ne 0) { $fail = 1 }

& $py -m ruff check backend tools tests
Write-Host "RUFF_EXIT=$LASTEXITCODE"
if ($LASTEXITCODE -ne 0) { $fail = 1 }

& $py -m bandit -q -r backend tools
Write-Host "BANDIT_EXIT=$LASTEXITCODE"
if ($LASTEXITCODE -ne 0) { $fail = 1 }

# Week 3 harness smoke check: exit 0 when it runs and honestly reports BLOCKED
$harnessLines = & $py -m tools.week3_harnesses all 2>&1
$harnessExit = $LASTEXITCODE
Write-Host "HARNESS_EXIT=$harnessExit"
if ($harnessExit -ne 0) { $fail = 1 }

$blockedCount = 0
$rezaFailed = 0
try {
    $payload = ($harnessLines -join "`n") | ConvertFrom-Json
    foreach ($item in $payload.results.PSObject.Properties) {
        if ($item.Value.status -in @("BLOCKED", "NO_DATA")) { $blockedCount += 1 }
        if ($item.Value.status -eq "FAIL") { $rezaFailed += 1 }
    }
    if ($payload.status -eq "FAIL") { $rezaFailed += 1 }
} catch {
    Write-Host "FAIL: harness output was not valid JSON"
    $fail = 1
}

Write-Host "ABBAS_BLOCKED_CRITERIA=$blockedCount"
Write-Host "REZA_FAILED_CHECKS=$rezaFailed"
if ($rezaFailed -ne 0) { $fail = 1 }

if ($fail -ne 0) {
    Write-Host "GATE_EXIT=1"
    Write-Host "GATE 3: RED"
    exit 1
}
Write-Host "GATE_EXIT=0"
Write-Host "GATE 3: REZA-SIDE GREEN, ABBAS-BLOCKED CRITERIA=$blockedCount (not full integrated Gate 3)"
exit 0
