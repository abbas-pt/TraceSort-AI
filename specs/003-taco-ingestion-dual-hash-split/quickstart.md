# D11 Quickstart

```powershell
$env:PYTHONPATH = 'C:\Users\hp\AppData\Roaming\Python\Python310\site-packages'
D:\TraceSort-Data\.venv\Scripts\python.exe -m pytest -q tests\test_d11_dataset_split.py
D:\TraceSort-Data\.venv\Scripts\python.exe -m simulation.dataset_split
D:\TraceSort-Data\.venv\Scripts\python.exe -m pytest -q
```

The module defaults to the roadmap input/output paths. All generated dataset files and audit JSON are written only under `D:\TraceSort-Data\datasets\taco_v34`.
