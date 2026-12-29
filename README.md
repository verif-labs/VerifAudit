# VerifAudit

Open-source auditing and verification toolkit for the VerifLabs ecosystem.

**v0.1.0 — prototype, not independently audited.** Supports the current
`parchis-audit-v9` export from Parchis and `verifdices-audit-v2` for arbitrary
configured dice sessions, plus Dominó v1 hands. It uses the public
[VerifCrypto](https://github.com/verif-labs/VerifCrypto) PyPI package, not the
private Parchis, VerifDices or VerifRand servers, their source repositories,
API keys or databases.

Requires Python 3.13 or newer. CI tests Python **3.13, 3.14 and 3.15**.
Installation uses the published VerifCrypto 0.1.3 package from PyPI.

## Container deployment

CI publishes `ghcr.io/verif-labs/verifaudit` to GitHub Container Registry
using the same tagging policy as the other VerifLabs services: commit SHA,
`pr-N` for repository-owned PRs, `latest` from main, and release tags.

```bash
podman run --rm -p 8003:8003 ghcr.io/verif-labs/verifaudit:latest
```

Open <http://localhost:8003>. The container runs as a non-root user and
requires no database, persistent volume, API credentials or upstream
service access. Configure Parchis' `PARCHIS_VERIFAUDIT_URL` to the
browser-visible HTTPS origin of this verifier. The `/healthz` endpoint
is available for container and Kubernetes health probes. Authenticate to
GHCR if the package is private.

## Verify a game offline

Save a Parchis audit from **Pruebas** (or the final statistics screen).

```bash
git clone https://github.com/verif-labs/VerifAudit.git
cd VerifAudit
python3.15 -m venv .venv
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

For Parchis, download **Compromisos** from the game browser (a separate
collection of receipts that browser saw before publication), or retain an
audit snapshot with its active pending commitment. Compare the observed
commitments with the final export:

```bash
verifaudit --observed before.json parchis-audit.json
```

Match success does not establish when the snapshot was saved. Observe the
scheduled time with your own trusted clock before the beacon is available.

## Verify arbitrary VerifDices sessions

VerifDices exposes a public ready session manifest and an authenticated
ordered history endpoint. Create a self-contained audit envelope by collecting
the manifest and **every history page from index 1**, for example for a
session with up to 100 roll requests:

```bash
URL=http://localhost:8001
ID=YOUR_SESSION_ID
curl -fsS "$URL/api/v1/sessions/$ID" > session.json
curl -fsS -H "Authorization: Bearer $VERIFDICES_API_KEY" \
  "$URL/api/v1/sessions/$ID/history?after=0&limit=100" > rolls.json
jq -n --slurpfile session session.json --slurpfile rolls rolls.json \
  '{format:"verifdices-audit-v2",session:$session[0],rolls:$rolls[0]}' > dice-audit.json
verifaudit dice-audit.json
```

For longer histories, fetch further pages using the last roll index as
`after` and concatenate them in order. Never silently omit a page. An
optional `--observed committed.json` accepts the independently saved initial
VerifDices session manifest. The same envelope works in the web interface.

The explicit format lets VerifAudit select the verifier without guessing
unknown JSON schemas. All configured dice (1–16) and ordered face arrays
(1–256 positions) supported by the VerifDices v1 protocol are accepted, including
D6, D20, repeated labels and arbitrary allowed JSON values. Each complete
roll has one proof per die with exact committed bounds. A terminal pending
roll's existing proofs are verified but excluded from the statistics.

A valid VerifDices history establishes only dice-proof and sequence integrity;
there is no application board, winner or game completion to verify. The
report says `scope: "dice"`, `complete: false`; `roll_count` counts completed
requests, whereas `statistics.total` counts individual verified dice outcomes.
Use the application-specific audit (such as Parchis) for replay or
`--require-complete`.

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
percentages and expected frequencies calculated from the committed face
array of each die. Repeated labels are grouped: for `["red","red","blue"]`,
red is expected 2/3 of the time and blue 1/3. JSON labels are compared
canonically (so `1`, `"1"` and `true` remain distinct). Numeric means are
reported only when every configured label is an integer; boolean, string
and mixed/structured dice have no numeric mean. Individual position counts
are also included in the JSON report. Dice are pooled only when their
theoretical outcome distributions match.

### Public randomness evidence

Successful reports also include an `evidence` object, shared by the CLI and
web API. The web report shows a plain-language explanation (English or Spanish,
automatically selected from the browser language), a diagram of the service
chain, and the actual public Quicknet or Evmnet rounds used by the audited dice.
For Parchis, the diagram follows requests from Parchis to VerifDices, VerifRand
and drand, with a separate explanation of the result returning in the opposite
direction. Direct dice audits show the randomness source flowing toward
VerifDices. Each Parchis throw has its own committed key; independent dice may
select the same beacon. The UI has a round selector to avoid rendering hundreds
of individual cards. Each round includes the verified randomness
and BLS signature, its scheduled publication time, the dice and completed
outcomes linked to it, and two independent public HTTP endpoints for comparison.
Network identity and public key are taken from the pinned VerifCrypto constants.
Rounds are identified by chain and round together; the links point to that chain.
In Parchis the per-player evidence groups all fresh sessions and displays the
first example; for generic dice it identifies the single committed session.
Each example includes its commitment, public key and verified completed roll, including the VRF proof, selected face index and JSON Pointer
to the exact proof in the original file. All completed rolls are verified;
the example is illustrative, not sampling-based verification.

Open the public round link and compare `round`, `randomness` and `signature`.
The signature is checked locally regardless of whether the links are opened.
No audit or player information is sent to drand; following a link only
requests the public chain and round from an external endpoint. The report
explains the remaining trust assumptions, including the need to independently
observe the commitment before the beacon and the operator's ability to
predict future rolls. Invalid reports have no verified evidence. Pending
proofs do not count as completed outcomes.

Statistics use only successfully verified completed outcomes, including
Parchis opening rolls and tie-breaks, never moves or pending requests.
Invalid reports have no statistics; valid incomplete histories are explicitly
labeled. Zero-roll dice have null observed percentages and mean.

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


### Import directly from a finished Parchis game

Parchis can open the web verifier with the audit already selected and begin
verification automatically. Configure `PARCHIS_VERIFAUDIT_URL` on Parchis
to this verifier's browser-visible origin (default `http://localhost:8003`).
The application opens a top-level browser tab and posts the documents to
`POST /import` as `application/x-www-form-urlencoded` fields `audit` and
optional `observed` containing the original JSON. The verifier loads the
documents into the ordinary upload inputs and uses the same strict
verification endpoint as a manual upload. The 16 MiB per-document limit
still applies. It never requests an arbitrary source URL, stores the
documents server-side, includes documents in query strings, or permits
cross-origin access to the regular JSON verification API. The browser
explicitly sends both documents to the configured verifier. Use HTTPS
and rate/body-size limits on public verifier deployments.


## What is verified

- Audit format and committed configuration; for Parchis v9, player seat order and
  one fresh D6 session per throw. No legacy Parchis formats are accepted.
- Each reservation binds the room, player, personal index, reservation
  sequence and the hash of the confirmed post-roll game/history at creation.
  The verifier reconstructs the two-player lookahead independently: the next
  two distinct players' dice are prepared concurrently; a six repeat reserves
  a fresh die for the repeating player without changing the following player's
  commitment. It verifies the exact personal reservation consumed on each
  legal turn, with a separate contiguous reveal sequence. The claimed draw
  request/completion times follow the committed beacon. Only victory can
  leave two unused reservations, with no results in statistics.
  Separate normal reservations have distinct groups and keys, but can
  independently select the same public beacon or be revealed out of beacon
  order. The verifier
  reconstructs the first eligible Quicknet/Evmnet beacon from VerifRand
  allocation time and recorded margin. Each receipt binds its allocation ID.
  The opening dice share one exact allocation; all commitments must precede the selected beacon
  and the verifier checks the entire candidate batch, including ties.
  The verifier checks the claimed pre-beacon receipt observation and preparation
  order, and reconstructs the binding from the actual replay.
- Separately captured Parchis observations (a full or partial collection) are
  matched to the exact committed receipts. The report states how many match,
  not that the whole history was observed independently.
- Configuration-derived VerifDices session IDs, committed public keys and
  receipts, independent player keys, and consistency of commitments.
- Pinned drand chain signatures, beacon round and randomness digest.
- Each VRF proof, bound to the committed anchor, draw index and actual face-array bounds;
  deterministic mapping to the stated die label.
- Contiguous per-player/session indices, with no gaps, duplicates or reordering
  in the supplied export.
- For Parchis, independent replay from the initial game state: opening/tie-breaks,
  turns, forced, manual and bot moves, safe squares, barriers, capture and goal
  bonuses, three-six penalty, final positions and winner. A marked bot move
  must follow the deterministic capture, safety, most-advanced exposed piece,
  or least-advanced protected piece strategy, in that order. The same check
  applies to moves marked as voluntary `auto`, `timeout` or `away`. The verifier checks the
  reason, online-only policy and claimed timeout deadline arithmetic, not
  independent wall-clock timing, physical presence or a lost connection.
  A bot marker is not cryptographic proof of who acted.
- Pending roll metadata and consistency of the optional observed commitments.

The public wire-protocol models and validators follow the VerifDices v2 specification;
VerifCrypto performs the cryptographic verification.

The isolated rules adapter is the deterministic, Apache-2.0 Parchis rules
implementation corresponding to the current Parchis audit format, including
the per-player bot strategy, not the game server.
Until production, Parchis and its adapter must evolve together when the rules
change; discard obsolete test audits. No legacy audit formats are supported.

## Trust boundaries

A successful report establishes **consistency of the supplied history**,
not unconditional fairness. A game or randomness operator could abandon a
game, hide other sessions, suppress an export or present a consistent prefix.
For the Parchis per-roll protocol, the VerifRand administrator can predict
prepared results after their public beacons because it holds the VRF
secrets. Parchis prefetches two personal dice ahead: its operator may know
both results before the corresponding plays. A malicious game operator could
use this advance knowledge. Ordinary players cannot retrieve
unrevealed results without the service credentials; the honest game logic
does not use the result to decide moves. Generic VerifDices sessions still
allow a sequence of draws from one beacon. Claimed timestamps in the JSON are not
independent timestamps. Player display names are not cryptographically
authenticated. A saved commitment snapshot only proves that the supplied
commitments match that snapshot. Players should independently observe the
commitments before the scheduled beacon and compare the included history
against the disclosed proofs or, for authorized clients, the VerifDices history. Frequencies are not cryptographic
proofs of fairness.

## Extend VerifAudit

`verifaudit.core` dispatches by the audit's explicit format identifier to an
application-specific adapter. Each adapter validates the format, commitments,
beacons and rolls, and may optionally replay application rules. It produces
a common structured report.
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

CI runs on Python 3.13–3.15 and builds the Python package. License: Apache-2.0.

## Dominó

Upload mano.json and optionally the original compromiso.json, or run
`verifaudit mano.json --observed compromiso.json --require-complete`.
Both the original five-field export and domino-audit-v1 are accepted.
The verifier checks the VerifRand receipt, Quicknet signature, VerifCards
shuffle, round-robin deal, double-six opening, turns, legal ends, forced
passes, empty hands, blocked hands, ties and scores. Local demos lack a proof.
The UI numbers seats from 1. JSON indices start at 0. A valid replay cannot
authenticate player identities or exclude a different legal history using
the same tiles. A final audit alone cannot prove prior observation.
