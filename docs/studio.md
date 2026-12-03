# Local challenge studio

Run python -m retract.studio --data .retract-lab --port 8765.
The server binds only to loopback, rejects unexpected Host headers, and
requires a per-process token for mutations. No user-supplied filesystem paths
or arbitrary queries are accepted by its API. It is not a production web service.

Six synthetic decisions share four facts. The primary approval revocation
invalidates risk, payment and settlement; the independent backup preserves the
redundant audit. The optimizer compares three declared strategies. The proof
challenge changes a cost and recomputes its hash, so rejection demonstrates a
semantic check rather than just checksum comparison. No external financial
operations occur.

Session state is in memory, while graph changes and proofs persist in each
Relate file. Reset starts a fresh file, never deletes prior evidence. A full
historical replay, generalized workflow editor, hosted multiuser deployment,
real autonomous agent adapter remain future work. A Chromium click-through test
is configured in native CI, including proof download and a screenshot artifact.
Native and browser CI must pass before release.

To run the browser acceptance test locally:

```sh
python -m pip install playwright
python -m playwright install chromium
python -m pytest -q tests/test_studio_browser.py
```

See [Mission Control](mission-control.md) for the additional history, branch,
financial and agent panels. The persisted journal is separate from the
original transient session messages.
