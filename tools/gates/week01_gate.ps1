# Full Gate 1 script. Any failure makes the week incomplete (Rules 26/27).
Set-Location -LiteralPath "D:\Machine learning\TraceSort\Main project"
$env:PYTHONPATH = ""
$py = ".\.venv\Scripts\python.exe"
$fail = 0
if ((git branch --show-current) -ne "Reza") { $fail = 1; Write-Host "FAIL: not on Reza" }
& $py tools\audit\leakage_check.py;          if ($LASTEXITCODE -ne 0) { $fail = 1 }
& $py -m pytest -m gate -q --tb=short;       if ($LASTEXITCODE -ne 0) { $fail = 1 }
& $py -m ruff check backend tools tests;     if ($LASTEXITCODE -ne 0) { $fail = 1 }
& $py -m bandit -q -r backend tools;         if ($LASTEXITCODE -ne 0) { $fail = 1 }
if ($fail -ne 0) { Write-Host "GATE 1: RED"; exit 1 }
Write-Host "GATE 1: GREEN"