# Zippto Night Owl

India AI Open 2026 · Round 2 · Data Analyst (GenAI) Build

**P0 through P14 complete locally.** The analytical implementation is frozen. The P13 private submission covers all seven mandatory items. The P14 public file set contains source code, SQL, tests and reviewed original aggregate evidence. Publication has not been authorized in this phase.

| Document | Scope |
| --- | --- |
| [README](README.md) | Findings, data acquisition, local startup, build and verification |
| [Release checklist](RELEASE_CHECKLIST.md) · [v1.0.0 draft](RELEASE_NOTES.md) | Local validation and public release scope |
| [Final validation](reports/FINAL_VALIDATION.md) · [JSON](reports/final_validation.json) | Evidence for 118 local tests, all 12 independently verified answers and 19 detected mutations |
| [CFO memo](reports/CFO_MEMO.md) · [Experiment readout](reports/EXPERIMENT_READOUT.md) | Decision, economics and uncertainty |
| [Dataset inventory](docs/DATASET_INVENTORY.md) · [Development log](DEVELOPMENT_LOG.md) | Input SHA-256 baselines and phase history |

The authorized local workspace retains the original v1.1 inputs, canonical data, complete answer table, one-page CFO PDF and the competition-only `submission/` directory. All 11 original hashes and 23 protected analytical hashes match P12. Full reproduction uses `python -m scripts.verify_release` after the data build and export steps.

The proposed remote is `https://github.com/Saranyanalluri/Zippto-NightOwl.git`. Local preparation uses `.p14-git/` because the workspace's `.git` metadata path is protected. Remote history and ownership access are unconfirmed. The hosted workflow is pending a future authorized push.
