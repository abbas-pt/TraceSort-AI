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

# Week 3 harness: parse owner-aware counts from JSON
$harnessLines = & $py -m tools.week3_harnesses all 2>&1
$harnessExit = $LASTEXITCODE
Write-Host "HARNESS_EXIT=$harnessExit"
if ($harnessExit -ne 0) { $fail = 1 }

$rezaFailedCount = 0
$abbasFailedCount = 0
$reviewCount = 0
$blockedCount = 0
$fixtureBasedCount = 0
$passCount = 0
$abbasFailedTasks = @()
$reviewTasks = @()
$blockedTasks = @()

try {
    $payload = ($harnessLines -join "`n") | ConvertFrom-Json
    $rezaFailedCount = $payload.reza_failed_count
    $abbasFailedCount = $payload.abbas_failed_count
    $reviewCount = $payload.review_count
    $blockedCount = $payload.blocked_count
    $fixtureBasedCount = $payload.fixture_based_count
    $passCount = $payload.pass_count
    $abbasFailedTasks = $payload.abbas_failed_tasks
    $reviewTasks = $payload.review_tasks
    $blockedTasks = $payload.blocked_tasks
} catch {
    Write-Host "FAIL: harness output was not valid JSON"
    $fail = 1
}

# Gate semantics: only Reza-side failures cause GATE_EXIT non-zero
$rezaFailedChecks = $rezaFailedCount
$abbasFailedCriteria = $abbasFailedCount
$reviewCriteria = $reviewCount
$abbasBlockedCriteria = $blockedCount
$fixtureBasedCriteria = $fixtureBasedCount

Write-Host "REZA_FAILED_CHECKS=$rezaFailedChecks"
Write-Host "ABBAS_FAILED_CRITERIA=$abbasFailedCriteria"
Write-Host "REVIEW_CRITERIA=$reviewCriteria"
Write-Host "ABBAS_BLOCKED_CRITERIA=$abbasBlockedCriteria"
Write-Host "FIXTURE_BASED_CRITERIA=$fixtureBasedCriteria"
Write-Host "PASS_CRITERIA=$passCount"

if ($rezaFailedChecks -ne 0) { $fail = 1 }

if ($fail -ne 0) {
    Write-Host "GATE_EXIT=1"
    Write-Host "GATE 3: RED"
    exit 1
}

# Honest verdict line
$verdictParts = @()
if ($rezaFailedChecks -eq 0) {
    $verdictParts += "REZA-SIDE VERIFIED"
} else {
    $verdictParts += "REZA-SIDE FAILED"
}
$verdictParts += "WITH HONEST ABBAS FINDINGS; INTEGRATED GATE 3 NOT GREEN"

$detailParts = @()
$detailParts += "REZA_FAILED_CHECKS=$rezaFailedChecks"
if ($abbasFailedCriteria -gt 0) {
    $detailParts += "ABBAS_FAILED_CRITERIA=$abbasFailedCriteria"
}
if ($reviewCriteria -gt 0) {
    $detailParts += "REVIEW_CRITERIA=$reviewCriteria"
}
if ($abbasBlockedCriteria -gt 0) {
    $detailParts += "ABBAS_BLOCKED_CRITERIA=$abbasBlockedCriteria"
}
if ($fixtureBasedCriteria -gt 0) {
    $detailParts += "FIXTURE_BASED_CRITERIA=$fixtureBasedCriteria"
}

$verdict = ($verdictParts -join "; ")
if ($detailParts.Count -gt 0) {
    $verdict += " (" + ($detailParts -join "; ") + ")"
}
Write-Host "GATE_EXIT=0"
Write-Host "GATE 3: $verdict"
exit 0