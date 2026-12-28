---
paths:
  - "lvtraj/config.py"
  - "lvtraj/vehicle.xsd"
  - "configs/**"
---

# Input files

- Every physical input is a mandatory XSD element with its unit in the name (`_kg`, `_m_s`, `_deg`, `_N`). No
  `minOccurs="0"`, no default in code.
- New input: XSD, example XML, `config._check` for cross-dependencies, `config._INT` for integers. `_INT` is keyed by
  tag name, so the tag becomes integer wherever it appears.
- `configs/generic_rtls.xml` is the baseline case: changing a value in it changes the baseline and needs the owner's
  approval. Adding a new mandatory element to it is expected when adding an input.
- All vehicle data is invented. Never commit real vehicle, engine or company data, even "approximate".
- The edit hook validates edited XML with `config.load`; a schema change re-validates every file in `configs/`.
