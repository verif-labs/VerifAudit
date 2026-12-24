# VerifAudit

Open-source auditing and verification toolkit for the VerifLabs ecosystem.

**v0.1.0 — prototype, not independently audited.** The first adapter supports
the current `parchis-audit-v2` export from Parchis. It uses the public
[VerifCrypto](https://github.com/verif-labs/VerifCrypto) PyPI package, not the
private Parchis, VerifDices or VerifRand servers, their source repositories,
API keys or databases.

## Verify a game offline

Save a Parchis audit from **Pruebas** (or the final statistics screen).

```bash
git clone https://github.com/verif-labs/VerifAudit.git
cd VerifAudit
python3 -m venv .venv
source .venv/bin/activate
pip install .
verifaudit /path/to/parchis-audit.json
```

The command prints a JSON report, and exits 0 for a valid audit, 1 for an invalid
audit. `verified: true` means the supplied history is valid. `complete: true`
means that history also contains a legal game-ending victory. To require a
complete match:

```bash
verifaudit --require-complete parchis-audit.json
```

For a commitment snapshot saved independently before drand published the
relevant beacon, compare the commitments with the final export:

```bash
verifaudit --observed before.json parchis-audit.json
```

Match success does not establish when the snapshot was saved. Observe the
scheduled time with your own trusted clock before the beacon is available.

## Optional local browser interface

```bash
pip install '.[web]'
verifaudit-web
```

Open <http://127.0.0.1:8003>. Select the audit JSON, optionally select an
independently saved commitment snapshot, and click **Verify audit**. Reports
include the individual verification checks, each player's verified roll
count and the winner (if complete), and can be downloaded as JSON. The
report also includes per-die and combined frequency tables, observed
percentages and mean values compared with the fair-D6 expectation (16.67%
per face, mean 3.5, expected count per face = total / 6). Statistics use
only successfully verified faces, including opening rolls and tie-breaks,
never moves or pending requests. Invalid reports have no statistics; valid
incomplete histories are explicitly labeled. Zero-roll dice have null observed
percentages and mean.

The UI and CLI use exactly the same Python verification engine. Crypto runs
in the VerifAudit process, not in JavaScript: when run locally, all audit
data remains on your computer. The application does not persist uploaded
documents, make outbound calls, use analytics, or access other services.
It binds to loopback by default. If hosted elsewhere, the file is transmitted
to that instance for processing; only use an instance you trust. A purely
browser-side verifier would require a separately reviewed portable
VerifCrypto runtime and is not included in this release.

The optional local HTTP API accepts JSON strings to preserve the original
document (including duplicate-key detection):

```bash
jq -Rs '{audit: ., observed: null}' parchis-audit.json |
  curl -fsS http://127.0.0.1:8003/api/v1/verify \
    -H 'Content-Type: application/json' --data-binary @-
```

Malformed input returns a 4xx response; well-formed invalid proofs return a
report with `verified: false`. There is a 16 MiB limit per file and a 20,000
event processing limit. The web service is a local tool, not hardened for
anonymous Internet traffic; add authentication/rate limits before hosting.

## What is verified

- Audit format, player seat order and one D6 session per player.
- Configuration-derived VerifDices session IDs, committed public keys and
  receipts, independent player keys, and consistency of commitments.
- Pinned drand chain signatures, beacon round and randomness digest.
- Each VRF proof, bound to the committed anchor, draw index and bounds;
  deterministic mapping to the stated die face.
- Contiguous per-player indices, with no gaps, duplicates or reordering
  in the supplied export.
- Independent replay from the initial game state: opening/tie-breaks,
  turns, automatic and manual moves, safe squares, barriers, capture and goal
  bonuses, three-six penalty, final positions and winner.
- Pending roll metadata and consistency of the optional observed commitments.

The isolated rules adapter is the deterministic, Apache-2.0 Parchis rules
implementation corresponding to the current Parchis audit format (source
revision `edbd3b42be3429b3dfcb074b203392cb81a1b951`), not the game server.
Until production, Parchis and its adapter must evolve together when the rules
change; discard obsolete test audits. No legacy audit formats are supported.

## Trust boundaries

A successful report establishes **consistency of the supplied history**,
not unconditional fairness. A game or randomness operator could abandon a
game, hide other sessions, suppress an export or present a consistent prefix.
The VerifRand administrator can predict future results after the beacon
because it holds the VRF secret. Claimed timestamps in the JSON are not
independent timestamps. Player display names are not cryptographically
authenticated. A saved commitment snapshot only proves that the supplied
commitments match that snapshot. Players should independently observe the
commitments before the scheduled beacon and compare the included history
against the public VerifDices history. Frequencies are not cryptographic
proofs of fairness.

## Extend VerifAudit

`verifaudit.core` dispatches by the audit's explicit format identifier to an
application-specific adapter. Each adapter validates the format, commitments,
beacons, rolls and application replay and produces a common structured report.
Add new format adapters without introducing dependencies on private services.

```python
from verifaudit import verify_document
from verifaudit.document import load_document
from pathlib import Path

report = verify_document(load_document(Path("parchis-audit.json")))
```

## Development

```bash
pip install '.[dev]'
ruff check .
ruff format --check .
python -m pytest -q
```

CI runs on Python 3.11–3.13 and builds the Python package. License: Apache-2.0.
