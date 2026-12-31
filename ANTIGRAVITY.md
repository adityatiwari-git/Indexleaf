# My first session with Indexleaf

Open the folder that contains `app/`, `backend/`, `tests/` and `run.py`. On Windows, double-click `Start-Indexleaf.bat`. For other systems, follow [the setup steps](README.md). If you want to study the code first, put this in Antigravity.

```text
I’m studying this project so I can explain each decision myself.
Read README.md, app/js/analysis.js and tests/analysis.test.js.
Leave the files as they are. Start with findInText.
Use the word “canopy” and show me the input, each step and the result.
Ask me to predict what happens if page 1 is blank.
Wait for me to answer before going to the next function.
```

## Start with a question

**Why does the screen say page 2 when the code says 1?**

Open `app/js/analysis.js` and find `findInText`. Try this example on paper.

```js
const paper = { pages: ["Morning light.", "Dense canopy."] }
const result = findInText(paper, "Canopy")
```

The array starts at zero. The search visits the first string and finds nothing. It then visits the string at index 1. The word starts at position 6. The code keeps the original spelling, records the index for opening the right page and adds one for the label the reader sees.

You should get one match, `pageIndex` equal to 1, the label `Page 2` and the word `canopy`. Find the test called “page order, count, case and original wording survive search” to see the same idea with two matches.

## Trace one action at a time

| What I click | First function to read | What happens next |
| --- | --- | --- |
| Add papers | `importFiles` in `main.js` | `readBatch` in `imports.js` reads one file at a time. `readPdf` in `pdf.js` extracts one string per page. `parseReferences` in `references.js` handles citation files. |
| Register | `Register.form_valid` in `backend/accounts.py` | Django creates the user, starts a session and redirects to the library. |
| Log in | `SignInForm` in `backend/accounts.py` | Django checks the email and password. The library page gets the signed-in account from the session. |
| Save notes | `submit` in `main.js` | `update` saves via `storage.js` for a guest or `account.js` for a signed-in reader. A note edit leaves the PDF untouched. |
| Find papers | `findPapers` in `main.js` | `connectSearch` in `discovery.js` sends a query via `account.js`. Only the selected records reach `addPapers`. |
| Search the library | `filterPapers` in `analysis.js` | Checks citation fields and notes. `collectionPage` in `library.js` draws the matching cards. |
| Compare | `comparePage` in `tools.js` | Each paper gets a column. `findInText` provides the excerpts. `evidence` draws the page links. |
| Duplicates | `duplicates` in `analysis.js` | A map records earlier papers with the same key. Each matching pair gets one entry and a list of reasons. |
| Export | `writeExport` in `main.js` | `toCsv` or `toRis` prepares the text. `download` in `ui.js` saves it locally. |

All JavaScript names in the table refer to `app/js/`. Start with the short files. `main.js` connects the buttons to functions. `dialogs.js` builds the forms. `samples.js` holds the sample citations. `app/index.html` is the page frame. `app/style/library.css` controls the library and `work.css` controls the tools and dialogs. You can skip the third-party PDF reader internals.

## How does the app know which papers are mine?

Open `backend/api.py` and look at `library`. Find where Django uses `request.user`. Trace the GET request back through `openLibrary` in `app/js/account.js`. Then find the test in `backend/tests.py` where two accounts save papers with the same key. Predict which PDF the second account can open before running the test.

On Windows, run this from the project folder after starting the app once.

```powershell
.\.venv\Scripts\python.exe run.py test backend.tests.Libraries
```

## Trace the fourth guest paper

1. In `backend/plans.py`, find the guest limits. Open `backend/urls.py` to see how Django puts them on the page.
2. Trace `addPapers` in `app/js/main.js` to `capacityMessage` in `app/js/plans.js`. Explain why an import of three references stops if the guest already has one paper.
3. In `app/js/storage.js`, find the second check inside the IndexedDB transaction. Imagine two tabs try to use the last slot.
4. For a free account, read `apply_changes` in `backend/api.py`. Why does changing a note still work when a library has 31 papers?
5. In `backend/test_plans.py`, find the tests for a downgrade, a report requested by a free account and a mixed batch of additions and deletions. Run them with `python run.py test backend.test_plans`.

## How do three databases fit in one library?

Open **Find papers** while signed in. Search for `10.1136/bmj.n71` in OpenAlex, save the result and search for `33782057` in PubMed. The two numbers point to the same paper. Find the line that labels the result **In library**.

1. Read `searchPapers` in `app/js/account.js`. Which two fields does it send to Django?
2. In `backend/api.py`, find `search_papers`. The server checks the session and input before it calls a database.
3. Read `pubmed` in `backend/discovery.py`. A title needs a list of matching IDs first. A PMID skips that step.
4. Compare `pubmed_records` and `openalex_record` in `backend/citations.py`. Both produce a title, authors and identifiers. Find where the OpenAlex abstract gets put back in word order.
5. Read `reviewResults` in `app/js/discovery.js`. Explain why a shared title deserves a warning while a matching DOI disables the checkbox.
6. Run `python run.py test backend.test_discovery` and `node --test tests/discovery.test.js`. Both use local examples. Predict the result of changing a DOI before you run the tests.

## What happens if the same library is open twice?

Sign into one test account in two browser profiles at the same local address. Edit a paper in the first profile and return to the second. Look for the reload message. Before reloading, try to change the same paper using the old version. Your first edit should survive.

Follow `watchSession` in `app/js/account.js`, `session` in `backend/urls.py` and `apply_changes` in `backend/api.py`. The revision is a number that increases on every successful save. Find where the database checks it. Run `python run.py test backend.test_sync` to see the tests.

## One change worth making yourself

The excerpts currently stop after four matches per paper. Find the two places where that limit is used, including the line a reader sees. Add a test for five matches. Then try showing three while keeping the total at five. Run `node --test` and make sure your explanation matches the code.

## Review workspace map (button → JS → API → database)

| Action | JS entry function | API endpoint | Database operation |
| --- | --- | --- | --- |
| Open **Reviews** | `loadReviewsList` in `review-actions.js` | `GET /api/reviews/` | Lists `Review` summaries scoped to `library.owner = request.user` |
| Create review / load demo | `handleReviewAction` (`rev-demo`) / `handleReviewSubmit` (`rev-new-form`) | `POST /api/reviews/` | Inserts `Review` row with `revision = 1` |
| Save criteria / dedup / screening / evidence | `persistReview` in `review-actions.js` | `PUT /api/reviews/<key>/` | Atomic update checking `revision` (`409` if stale), increments `revision` |
| Delete review | `handleReviewAction` (`rev-delete-confirm`) | `DELETE /api/reviews/<key>/` | Deletes `Review` only (`Paper` rows remain untouched) |
| Restore review backup | `handleReviewSubmit` (`rev-restore-form`) | `POST /api/reviews/restore/` | Validates `Indexleaf-Review-1`, remaps all IDs, clears foreign `paperId`, inserts `Review` |
| Printable Pro report | `handleReviewAction` (`rev-report-pro`) | `POST /api/reviews/<key>/report/` | Checks `plan_for(user) == "pro"`, recomputes PRISMA counts server-side, renders `review_report.html` |

## Worked example of PRISMA counts

Look at `createExampleReview()` in `app/js/review-model.js` and `computeFlow()`:
- **Identified:** `12` source records (8 from Fictional Database A + 4 from Fictional Database B)
- **Duplicates removed:** `2` confirmed DOI matches → **10** records enter screening
- **Title/abstract excluded:** `3` → **7** reports sought for retrieval
- **Not retrieved:** `1` marked unavailable → **6** reports assessed at full text
- **Full-text excluded:** `2` (`Wrong outcome`: 1; `Insufficient detail or protocol only`: 1) → **4** included reports
- **Distinct studies:** 2 of the 4 included reports share one `studyId` (the 2022 cohort and 2024 follow-up), so `studyKeys.size` is **`3` studies** representing **`4` reports**.

## Account, backup, and billing map

| Feature | Entry point | Key files & migrations |
| --- | --- | --- |
| Registration, login, verification, password reset | `/register/`, `/login/`, `/verify-email/`, `/password-reset/` | `backend/accounts.py`, `UserVerification` (`0004_email_verification.py`) |
| Account settings, full ZIP export/restore, deletion | `/account/`, `/account/export/`, `/account/restore/`, `/account/delete/` | `backend/pages.py`, `backend/backups.py`, `backend/cleanup.py`, `PendingDocumentDeletion` (`0006_reliable_storage_and_billing.py`) |
| Checkout binding, cancel & billing status | `POST /account/billing/checkout/`, `POST /account/billing/cancel/`, `GET /account/billing/status/` | `backend/billing.py`, `backend/pages.py`, `CheckoutSession` + `UnmatchedBillingEvent` (`0007`, `0008_checkout_hardening.py`) |
| Signed webhooks (Razorpay, Lemon Squeezy, Paddle) | `POST /api/billing/webhook/` | `backend/billing.py` (`_check_paddle_signature` with 5s default `ts` window, `last_event_at` reconciliation, `BillingEvent` idempotency) |
| Deployment profile & env vars | `DJANGO_SETTINGS_MODULE=backend.hosted` | `backend/hosted.py`, `deploy/README.md` (`INDEXLEAF_PUBLIC_SIGNUP`, `INDEXLEAF_PADDLE_WEBHOOK_TOLERANCE`, SMTP, S3/R2) |

## First three functions worth studying next

1. `computeFlow` in `app/js/review-model.js` (and its Python mirror `compute_flow` in `backend/reviews.py`).
2. `decideTitleAbstract` and `undoLastDecision` in `app/js/review-model.js` (how invalidation keeps totals honest without deleting notes).
3. `apply_event` and `_check_paddle_signature` in `backend/billing.py` (how server-bound checkout references and timestamped signatures protect subscriptions).

## If you want to rebuild it yourself in an empty folder

Keep this copy as a working reference. Start a separate empty project in Antigravity. Give it just this first task.

```text
Build the first screen of Indexleaf, a small research paper library.
Use plain HTML, CSS and JavaScript modules. Start with three fictional
papers in an array. Show a title, author, year and reading status.
Add search and a bookmark button. Use a white page, a soft green sidebar
and a readable serif heading. Keep the labels short.
Write one small function each for filtering, rendering and bookmarking.
Show how I can test them. Stop after this screen. Leave payments out.
```

Next, add storage and test a reload. Then import the CSV. Compare two papers and check the result by hand. Add PDF reading last. Keep the original examples unchanged so you can spot a regression.

## A small research exercise

Can two people independently find the same supporting passage? Start with the two fictional PDFs. Write the correct pages down before timing a search. Compare a regular PDF reader and Indexleaf. Record the query, source, correct page, page chosen and elapsed time. Alternate which tool goes first and use fresh examples. Report misses as well as times. Two practice files can show whether the procedure works. A claim about researchers needs a larger independent evaluation.

If you later write this up, describe the parts you implemented, what you used coding assistance for and what you verified. Keep private papers outside the folder shared with a coding assistant.
