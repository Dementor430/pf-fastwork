# pf-fastwork
Unofficial faster hashing pipeline for pirateface's pf work

## Tests

```
nix-shell --run 'uv run --locked pytest'
```

The golden suite in `tests/` builds every case with stock `pirateface==0.3.0` and with each builder registered in `tests/builders.py`, and fails on any byte of difference. It talks only to an in-process fake hub on 127.0.0.1.
