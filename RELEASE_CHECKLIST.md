# Zippto Night Owl release checklist

- [x] All seven mandatory submissions are mapped to the original brief in the private submission. [Release inventory](RELEASE_NOTES.md)
- [x] The private CFO PDF is one A4 page. [Editable memo](reports/CFO_MEMO.md)
- [x] All six dashboard pages, filters, empty state, scenario controls and downloads passed the offline Chromium smoke. [Dashboard evidence](reports/FINAL_VALIDATION.md)
- [x] Six dashboard screenshots, 24 interactive chart exports and six static chart exports are present.
- [x] README link targets and commands were checked. The Python dependency set resolves in the validation environment.
- [x] All 118 tests passed in the full regression run.
- [x] Two fresh isolated builds matched 81 published artifacts byte for byte. All 12 answers and 19 mutations passed independent verification.
- [x] All 11 source and 23 protected hashes match their baselines. Generated workspace caches were removed.
- [x] The supplied brief and dataset documentation were reviewed for redistribution terms. They contain no redistribution grant. The source package and customer- or rider-level derivatives remain local pending written permission or confirmed organizer instructions.
- [x] The reviewed public set excludes the organizer inputs, private package and row-level derivatives.
- [ ] Confirm permission to publish the reviewed public set, then check remote branches and tags before pushing. The supplied data remain excluded. No license was added.

Run the isolated analytical release check from the repository root with Python 3.12, the pinned dependencies and local Chromium available.

```powershell
python -m scripts.verify_release
```

See the [final validation report](reports/FINAL_VALIDATION.md) and [machine-readable evidence](reports/final_validation.json) for the regression result, integrity checks, reproducibility and hygiene findings.
