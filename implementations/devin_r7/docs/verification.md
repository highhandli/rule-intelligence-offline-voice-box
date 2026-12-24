
# Verification

Recommended smoke verification from a clean checkout:

```powershell
$env:PYTHONPATH = "src"
python -m compileall -q src tests examples
python -m unittest discover -s tests -v
python examples\demo.py
```

Expected properties:

- `compileall` exits with status 0;
- unittest discovery completes without failures (403 tests in the r35-season export smoke run);
- `examples/demo.py` writes generated output under `evidence/`;
- absent private corpus files do not break the unit suite.

If `python` resolves to a different interpreter than intended, use an explicit Python 3.10+ executable.
