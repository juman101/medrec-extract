# medrec

Pull medications out of medical-record PDFs, typed or scanned, with the page each one came from. Check them against written rules. Give a nurse or physician reviewer a screen to correct and sign off, and give the claims adjuster a summary. Score the extraction against a labelled set so you know how accurate it is.

Built for workers' compensation claims and utilization review, where **a person makes every decision** and the software only prepares the evidence.

> Status: working prototype on synthetic records. Not for real patient data without a security review, a business associate agreement (BAA) with every vendor that touches the data, and clinical sign-off on the rules.

## What it does

```
PDF (typed or scanned)
  │
  ├─ Claude reads the whole PDF (no separate OCR step) and returns, per medication:
  │    name, dose, frequency, route, start date, prescriber, status, page, verbatim quote
  │
  ├─ Citation check: each quote is matched against that page's text layer
  │    verified · wrong page (found elsewhere) · not found · scanned page (person checks)
  │
  ├─ Rules (YAML): max daily dose, opioid MME/day, duplicate NSAIDs, opioid + benzodiazepine,
  │    missing fields, unverified citations. Each hit names the rule, drug and page.
  │
  ├─ Reviewer screen: table next to the source PDF. Click a page link to jump to it.
  │    Accept, correct, reject or add rows, then sign off.
  │
  ├─ Adjuster screen: counts, flags, MME/day and the reviewed medication list.
  │
  └─ Accuracy test: precision/recall per medication and accuracy per field,
       plus AI cost per case.
```

## Screenshots

**Clinical review.** Each extracted medication sits next to the source PDF. Click a page link and the viewer jumps to it. Pages 2 and 3 of this case are scanned faxes, so the tizanidine entry is marked *no text layer* for the reviewer to check by eye.

![Reviewer screen with a scanned page open](docs/screenshots/review-scanned-page.jpg)

The citation check caught a quote cited on page 1 that is really on page 4. *found on p.4* opens the right page.

![Reviewer screen showing a wrong-page citation](docs/screenshots/review-wrong-page.jpg)

**Adjuster summary.** Rule flags before review: 90 MME/day of oxycodone, two NSAIDs at once, opioid plus benzodiazepine.

![Adjuster summary with rule flags](docs/screenshots/adjuster-flags.jpg)

After the reviewer signs off:

![Adjuster summary after sign-off](docs/screenshots/adjuster-signed-off.jpg)

**Case list** and **audit log** (admin only; the hash chain is checked on every load):

![Case list](docs/screenshots/cases.jpg)
![Audit log](docs/screenshots/audit-log.jpg)

<sub>Screenshots use the synthetic cases in `samples/`. The extracted rows in them come from the answer keys, with one wrong-page citation added on purpose to show the check, not from a live model run.</sub>

## Quick start

```bash
git clone https://github.com/juman101/medrec-extract && cd medrec-extract
uv sync
uv run pytest                     # 46 tests, no API key needed

ant auth login                    # or: export ANTHROPIC_API_KEY=...
uv run medrec extract samples/cases -o out/
uv run medrec eval samples/labels out/
```

`extract` writes one JSON report per case (see [the schema](src/medrec/schema.py)) and prints the cost of each case. `eval` prints precision, recall and F1 per medication, accuracy per field, AI cost per case, and every error by case.

### The review app

```bash
export MEDREC_DATA_KEY=$(uv run medrec keygen)    # encrypts stored PDFs and results
uv run medrec adduser rita reviewer
uv run medrec adduser adam adjuster
uv run medrec serve                               # http://127.0.0.1:8000
```

Upload a PDF as the reviewer. Extraction runs in the background; open **Clinical review** when the case shows `ready`.

| Role | Can do |
|---|---|
| `reviewer` | upload, see the source PDF, correct rows, sign off, export JSON |
| `adjuster` | see the case summary only (no PDF, no edits) |
| `admin` | everything above plus the audit log page |

## Run inside Tooldesk

medrec is also a Tooldesk app (plugin key `medrec`, registered through the `tooldesk.plugins` entry point in
`pyproject.toml`). Inside Tooldesk it keeps its data in the platform database (tables `medrec_cases` and
`medrec_decisions`, every row tagged with its workspace) and uses the platform's login, roles, metering and audit log
instead of the review app's own users and audit file. Code: `plugin.py`, `ui.py`, `ui_models.py`, `demo.py`,
`templates/medrec/`.

- **Setting `data_key`** (secret): Fernet key that encrypts each stored PDF and report (`uv run medrec keygen`). Empty
  means `MEDREC_DATA_KEY` from the server environment; with neither, uploads are refused unless
  `MEDREC_ALLOW_PLAINTEXT=1` (synthetic files only).
- **Roles**: owner, admin and member review (upload, open the PDF, accept/edit/reject each medication, export JSON).
  Viewer gets the read-only adjuster summary.
- **Extraction** runs while the upload request waits (25 MB limit). Each Claude call is metered as `llm_call` with its
  cost. Upload, every review decision and every export go to the platform audit log.
- **No Anthropic credentials** (or `MEDREC_NO_LLM=1`): the three synthetic sample cases get a demo result built from
  their labels in `samples/labels` (marked "demo data" on every screen; it is not model output). Any other PDF is stored
  and marked "needs ANTHROPIC_API_KEY". New workspaces are seeded with those three cases.
  The plugin ships copies of the samples in `src/medrec/demo_samples/`; a test fails if they drift from `samples/`.

Standalone, without Tooldesk (one demo workspace in SQLite, seeded):

```bash
uv run uvicorn medrec.ui_app:create_app --factory --port 8807    # http://127.0.0.1:8807/app/
```

Routes, relative to where the app is mounted:

| Method | Path | Who | What |
|---|---|---|---|
| GET | `/` | all | case list |
| GET, POST | `/upload`, `/cases` | reviewers | upload form; multipart `file` (+ optional `name`) |
| GET | `/cases/{id}` | reviewers | review page: medications, citation badges, rule checks, PDF viewer |
| POST | `/cases/{id}/decisions` | reviewers | form `index`, `decision` = accept, edit or reject; for edit, any of `name dose frequency route start_date prescriber status page` |
| GET | `/cases/{id}/pdf` | reviewers | the source PDF, decrypted on the fly |
| GET | `/cases/{id}/summary` | all | read-only adjuster summary |
| GET | `/cases/{id}/export.json` | reviewers | medications after review, each with its decision, plus rule hits and MME |
| GET | `/api/cases`, `/api/cases/{id}` | all, reviewers | the same data as JSON |

![Tooldesk case page](docs/screenshots/plugin-case.jpg)

## Synthetic data

`samples/cases/` has three made-up case files, and `samples/labels/` has their answer keys. Every page is stamped SYNTHETIC; every name, clinic and claim number is invented. They cover:

- **case_001**: typed lumbar strain file. One drug discontinued, one listed on two pages.
- **case_002**: typed shoulder file. 90 MME/day oxycodone, two NSAIDs at once, opioid plus benzodiazepine.
- **case_003**: knee file with **two scanned fax pages** (no text layer, noise, skew) and a gabapentin dose change, so the same drug appears twice at different doses.

Regenerate them with `uv run python scripts/make_synthetic.py`. Labels come from the same data that draws the pages, so the two can't drift apart.

## How accuracy is measured

1. **Match** each labelled medication to at most one extracted one, by normalized drug name (brand names map to generics), then dose, then page.
2. **Medication level**: missed ones count against recall, invented ones against precision.
3. **Field level**: on matched pairs, compare dose (as mg), frequency (as doses per day plus the as-needed flag), start date, prescriber (surname) and page (any page where the label says the entry appears).
4. Every error is listed by case, so you can see *what* went wrong, not just a score.

When the AI is wrong, the system catches it in three ways:

- The **citation check** flags any quote it cannot find on the cited page.
- **Scanned pages** are always marked for a person to check.
- The **reviewer** must decide on every row before signing off.

## Rules

Rules live in [`src/medrec/medication_rules.yaml`](src/medrec/medication_rules.yaml): drug classes, brand-name aliases, MME factors and the rules themselves. The values there are **examples to show the mechanism, not clinical guidance**. A clinical team must write and approve the real set. Add a rule type by adding a `_rule_<type>` method in [`rules.py`](src/medrec/rules.py).

## Security notes

What is built in:

- **Encryption at rest**: every stored PDF and JSON file is encrypted with Fernet (AES-128-CBC + HMAC) under `MEDREC_DATA_KEY`. The server refuses to start without a key unless `MEDREC_ALLOW_PLAINTEXT=1` (synthetic data only). Files are mode `0600`.
- **Access control**: every route needs a login. Roles decide what each user can open. Passwords are salted PBKDF2-SHA256 with 600k iterations.
- **Audit log**: failed logins, views, uploads, PDF opens, edits, sign-offs and exports are appended to a hash-chained JSONL file. Editing or deleting a past line breaks the chain, and the admin page shows where. The log records who, what, when and which case, never medication names or patient details.
- **Headers**: no caching, a strict CSP, no framing by other sites, no referrer.
- **Temp files**: the PDF is written decrypted only to a private temp folder during extraction, then deleted.

What a real deployment still needs:

- TLS in front of the app (HTTP Basic sends the password on every request).
- SSO/MFA instead of local passwords, and session timeouts.
- A BAA with your model provider covering this use, with zero data retention where available, plus BAAs with your host and backups.
- Key management (KMS) and key rotation instead of an environment variable.
- Shipping the audit log to write-once storage.
- A penetration test and a HIPAA risk assessment.

## Layout

```
src/medrec/
  extract.py       Claude call, structured output, cost per case
  pdf.py           page text, scanned-page detection, citation check
  rules.py         YAML rules engine        medication_rules.yaml
  normalize.py     dose / frequency / drug-name parsing
  evaluate.py      accuracy scoring
  store.py         encrypted case storage
  auth.py          users, roles, password hashing
  audit.py         hash-chained audit log
  web.py           FastAPI review app       templates/
  cli.py           medrec extract | eval | serve | keygen | adduser
  plugin.py, ui.py, ui_models.py, ui_app.py, demo.py, context.py   Tooldesk app
scripts/make_synthetic.py
samples/cases, samples/labels
tests/
```

## License

MIT. Not a medical device, and not medical or legal advice.
