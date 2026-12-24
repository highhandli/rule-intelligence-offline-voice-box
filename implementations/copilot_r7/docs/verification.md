
# Verification

Recommended smoke verification from a clean checkout:

```powershell
python -m compileall -q .
python -m unittest discover -s tests -v
python examples\basic_usage.py
```

Expected properties:

- `compileall` exits with status 0;
- unittest discovery completes without failures (252 tests in the r35-season export smoke run);
- the example prints deterministic outcomes for a registration/query sequence and a comparison query;
- no private corpus file is required.

The full continuous replay CLI originally compared against a private r33 corpus. That corpus is not included. The replay implementation remains covered through tests using synthetic rows and `r34_authored_surface_stream.json`.
