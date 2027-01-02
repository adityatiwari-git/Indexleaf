# Indexleaf

Indexleaf is a reading desk for research papers. Bring in a folder of PDFs or a list of references, take notes and compare studies side by side. You can use a guest library or register with an email and password.

## Compare two PDFs without saving them

Open [quick comparison](http://127.0.0.1:8660/compare-research-papers/) after starting the local server. Choose one or two PDFs, or try the two fictional practice reports. Search for a phrase, enter your notes and download a CSV before leaving. The tool reads the files inside the page. It needs a recent browser and a text layer for search. You can also open a [worked analysis example](http://127.0.0.1:8660/research-paper-analysis/) and download a blank comparison matrix.

Use **Add papers** inside the library to keep a copy. Signed-in library imports upload to the server. Guest library imports use browser storage.

## Hosting Indexleaf

The [commercial launch checklist](docs/LAUNCH_CHECKLIST.md) covers domain setup, email verification, operator details, a separate Razorpay sandbox and the go-live checks. The [Ubuntu VPS guide](deploy/vps/README.md) includes installation, automatic HTTPS, PostgreSQL, backups and recovery. Local operation stays free of payment requests. The optional hosted checkout is INR only and defaults to off.

## Start on Windows

1. Install Python 3.10 or newer if it isn't on your computer. If the old version of Indexleaf is running, press **Ctrl+C** in its terminal.
2. Open the project folder and double-click **Start-Indexleaf.bat**. The first run needs internet access to install Django and Django REST Framework into `.venv`.
3. Keep the terminal open. If your browser doesn't open, visit [Indexleaf on this computer](http://127.0.0.1:8660/). Press **Ctrl+C** in the terminal to stop the server.

## Start on macOS or Linux

Use Python 3.10 or newer. Open a terminal in the project folder.

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python run.py
```

On later runs, activate the environment and run `python run.py`. It prepares the database and serves the app at `http://127.0.0.1:8660/`. Django renders the pages, so opening the HTML file directly won't work.

## Plans and access

Click the paper count in the sidebar to see the current plan. The 12 practice citations have their own sample library. Add personal PDFs and citations through **Add papers**.

| Feature | Guest | Free account | Starter | Pro | Researcher |
| --- | --- | --- | --- | --- | --- |
| Price (30 days) | Free | ₹0 | ₹19 (US$1) | ₹79 (US$3) | ₹149 (US$6) |
| Personal papers, including Trash | 3 | 30 | 75 | 500 | 2000 |
| Papers in one comparison | 2 | 4 | 6 | 20 | 40 |
| New notes and collection changes | This tab | Saved | Saved | Saved | Saved |
| Search PubMed, Crossref and OpenAlex | No | Yes | Yes | Yes | Yes |
| Named comparison projects | No | Yes | Yes | Yes | Yes |
| Printable comparison & PRISMA reports | No | No | No | Yes | Yes |

All plans keep basic search, insights, duplicate review, CSV, RIS, BibTeX and JSON export. Sample papers are excluded from the personal paper count. Moving a paper to Trash does not free a slot. If a batch would exceed your limit, the app asks for a smaller batch. Existing libraries above a limit remain readable, editable and exportable. Larger saved comparisons stay on file if you switch to a smaller plan.

## Where your library lives

| Mode | Where your work is saved | Who can see it |
| --- | --- | --- |
| Guest | Papers and PDFs in browser storage. New notes and collection changes in this tab only. | Anyone using that browser profile can see the saved papers. |
| Registered | SQLite and PDF files under `data/` on the computer running Indexleaf | The signed-in account through the app. People with access to the files on disk can also read them. |

**Upgrading from v0.1.0**. Open the same address in the same browser profile. Your previous library is the guest library. Clearing site data removes guest records. If the examples open, choose **My library** at the bottom of the sidebar.

Choose **Register** to create a local account. Use a unique password of at least 10 characters. Registration signs you in and opens an empty personal library. **Log out** returns to your guest library. Every account has its own papers, notes, bookmarks, collections, trash and PDFs. Tabs in the same browser profile share a login. Save edits before switching accounts.

To keep your guest notes, stay in the same tab. Save any open edits, register or log in, then click **Copy guest papers** in the empty library or in **Plans and usage**. Choose the records and click **Copy selected**. Attached PDFs, saved notes and the collection for each paper come with them. Samples, Trash and guest records already copied into this account are skipped. The originals remain visible in the guest library. Later edits stay separate.

Guest notes and collection changes survive a reload in the same tab. After the tab closes, a new session starts with your previous stored annotations, if any. An export provides another way to keep temporary notes. Keep exports and PDFs private.

The standard launcher runs on this computer. Only **Find papers** needs an online database. Signed-in sessions on the same server share a single account library. Indexleaf checks for changes when you return to a tab and every 45 seconds while a signed-in tab is visible. If another session has saved changes, copy any unsaved text and choose **Reload library**. A stale save cannot overwrite newer work.

A [separate deployment guide](deploy/README.md) describes the optional invitation-only PostgreSQL preview. Your local data stays on this computer unless you deliberately transfer it. The local server prints email verification and password reset links in the terminal. Hosted deployments can send them through SMTP. A trusted operator who controls this computer can reset a local password with `python run.py changepassword reader@example.org` in the project environment, substituting the account's email. Keep the development server on your own machine.

## Back up and restore your research

1. Sign in and open **Plans and usage → Account settings → Back up your research**.
2. Keep the ZIP private. It contains the original PDFs, library records, extracted text, notes, collections, comparison projects and reviews. Account credentials and payment details stay separate.
3. To check a backup, open **Restore backup** in an empty account with sufficient plan limits. The restore replaces the built-in sample library and settings. It preserves the links between papers, studies, decisions and evidence.
4. Check the restored PDFs and reviews before deleting any account. Older ZIP exports only contain metadata and review JSON. Import those files separately and attach the originals again.

While editing evidence, wait for **Saved**. If a request fails, the workspace keeps your changes open. Click **Retry** after reconnecting. A search with incomplete imports stays marked partial. An empty review remains a draft. A fully screened review can end with zero eligible studies.

## Find a paper online

1. Sign in. Open **Find papers** in the sidebar or **Add papers → Find papers online**.
2. Choose **PubMed** and enter `33782057`. Click **Search**. Check the title and open **Abstract**.
3. Tick the paper and click **Add 1 paper**. Open the saved reference to take notes or attach your own PDF.
4. Open **Find papers** again. Choose **Crossref** or **OpenAlex** and search for `10.1136/bmj.n71`. The matching DOI should be marked **In library**.

All three databases accept a title or DOI. PubMed also takes a PMID or PubMed link. OpenAlex takes a work ID such as `W3118615836`. Crossref title searches cover journal articles, conference papers, posted content and book chapters. A DOI lookup goes straight to the record. You can select several results at once. If you open the search inside a personal collection, the papers go into that collection.

Search returns up to ten citations. Abstracts depend on the source. Check the citation and original publication before quoting. A match on DOI, PMID or OpenAlex ID prevents a repeat import from the results. A similar title is only a prompt to review. Papers in Trash can be restored. To add full text, open the paper and choose **Attach PDF**.

### What goes online

Indexleaf sends the search terms or identifier to the selected database only when you press **Search**. For a PubMed keyword search it also requests the matching records by ID. Your account email, library, notes and PDFs stay out of these requests. The search box at the top of the library still works offline. Avoid putting confidential details in an online search. See the [NCBI disclaimer and copyright notice](https://www.ncbi.nlm.nih.gov/home/about/policies/).

For local testing you can start without any keys. The server allows 15 searches per account per minute. Each database has its own usage limits. If a source is busy, wait or choose another. Indexleaf leaves your library unchanged until you click **Add**.

If you run a shared instance, set `INDEXLEAF_CONTACT_EMAIL` to the operator's contact address for NCBI and Crossref. Optional `NCBI_API_KEY` and `OPENALEX_API_KEY` values belong in the server environment. Restart after changing them. Indexleaf reads operating system variables directly. Keep keys out of the repository and browser. See the [NCBI guidelines](https://www.ncbi.nlm.nih.gov/books/NBK25497/), [Crossref access documentation](https://www.crossref.org/documentation/retrieve-metadata/rest-api/access-and-authentication/) and [OpenAlex API limits](https://developers.openalex.org/how-to-use-the-api/rate-limits-and-authentication).

## Try it with the practice papers

1. Start as a guest. Click **Add papers** and select `examples/Field-A.pdf` and `examples/Field-B.pdf`. Both are fictional.
2. Save a note, then register in this tab. Choose **Copy guest papers** and copy both papers.
3. Open **Compare**, choose the two papers and search for `canopy`. Click **Save project**, enter a name and save.
4. Log out, log in again and open **Saved projects**. The comparison should reopen with the search phrase and your latest notes.
5. Import `examples/references.csv` into your account and open **Duplicates** to inspect the flagged pair.

### Test paid plan previews locally

Paid plans are local previews with billing off. Planned 30-day prices are **Starter** (`₹19` / `US$1`), **Pro** (`₹79` / `US$3`), and **Researcher** (`₹149` / `US$6`). The following command changes the local Django group for a registered test account. Replace the email with the one you registered. Run it from the project directory using the same environment and data directory as your server.

```powershell
.\.venv\Scripts\python.exe run.py setplan reader@example.org pro
```

On macOS or Linux use `python run.py setplan reader@example.org pro` inside the activated virtual environment. Use `starter`, `pro`, or `researcher` to preview each paid tier, or `free` to return to the free plan. Reload the library. On **Pro** or **Researcher**, open a comparison and choose **Report** to download the self-contained printable HTML file. Check the original pages before quoting.

Local operators control their own data and code. These limits demonstrate the product workflow. A commercial deployment needs a hosted service to manage subscription state and access.

## What you can do

- Search public databases from a signed-in account and save selected citations with their available abstracts.
- Import PDFs, RIS, NBIB, BibTeX, CSV, TSV and Indexleaf backups. You can also paste references or add a citation by hand.
- Organise papers by collection, bookmark and reading status. Move papers to Trash and restore them later.
- Record the question, methods, findings and limitations of each study. Compare papers side by side and jump from a matching passage to the page in its PDF.
- Search titles, citation details and notes. In Compare and Insights, search for a phrase in extracted text. PDF.js extracts text in the browser. In account mode, the local server saves the text and the original PDF.
- Explore counts by year, journal, reading status and title terms. Review possible duplicates by DOI, PubMed ID, OpenAlex ID or normalised title. You decide which records to keep.
- Export selected papers or the current view as CSV, RIS, BibTeX or an Indexleaf JSON backup.
- **Reviews workspace (`Reviews` in the sidebar):** Run structured literature reviews separately from saved paper comparisons. Start from selected papers, a collection, an empty workspace, or the clearly labelled fictional reading-reminders demo. Each review tracks:
  - **Overview:** Title, plain or structured (PICO) research question, scope, objectives, date range, inclusion/exclusion criteria with timestamped change history, and flagged decisions when criteria change.
  - **Search log & deduplication:** Saves provider totals, displayed counts, imported counts, and partial/unknown status separately. Matches DOI, PMID, and OpenAlex ID conclusively and suggests similar title/year/author pairs for confirmation. Removing a duplicate in a review preserves provenance and never deletes the library paper.
  - **Screening:** Two stages (`Title & abstract` → `Full-text eligibility`) with Include (`I`), Exclude (`E`), Unsure (`U`) shortcuts, retrieval tracking (`sought`, `retrieved`, `unavailable`), required primary full-text exclusion reasons, decision history, and undo.
  - **Evidence:** Editable table for included reports with optional computational columns (`Dataset`, `Evaluation metric`, `Comparison method`, `Validation`), custom fields, verbatim excerpts separate from interpretation, clickable source links, and explicit multi-report-to-one-study linking.
  - **Report:** Derived PRISMA 2020 flow diagram (SVG + text equivalent + attribution + Draft badge), descriptive charts, Method × Outcome evidence map (marking empty cells as gaps in this collection), formula-safe CSV exports, review JSON backup with remapped ID restoration, and a Pro preview printable consolidated HTML report.

## Five-minute review walkthrough

1. Open **Reviews** in the sidebar. As a guest, click **Preview example review** (or log in and click **Load example review**).
2. Check **Overview** to see the research question, PICO template, criteria, and next-action button.
3. Open **Search log** to see both fictional database runs and the 2 confirmed duplicates (with Undo).
4. Open **Screening**, switch the filter to `all`, and inspect Stage 1 (title/abstract) and Stage 2 (full-text eligibility with exclusion reasons).
5. Open **Evidence** to see the 4 included reports (with 2 reports linked to 1 shared study) and toggle optional computational columns.
6. Open **Report** to inspect the derived PRISMA 2020 diagram (`12 → 2 dupes → 10 screened → 3 excl → 7 sought → 1 unavail → 6 assessed → 2 excl → 4 reports / 3 studies`), descriptive charts, evidence map, and exports.

## Code and tests

Start with [the study guide](ANTIGRAVITY.md). The interface uses plain HTML, CSS and JavaScript modules. `app/js/main.js` connects actions to `storage.js` for guests and `account.js` for signed-in readers. `app/js/review-model.js` holds pure review logic, deduplication, screening rules, and PRISMA 2020 counting (mirrored server-side in `backend/reviews.py`). `app/js/reviews.js` and `app/js/review-actions.js` render and drive the Reviews workspace. `backend/accounts.py` handles registration, login, email verification (`/verify-email/`), and password reset (`/password-reset/`). Django handles password hashes, sessions, CSRF checks and logout. `backend/api.py` uses Django REST Framework to save account data and check paper ownership. `backend/pages.py` serves `/welcome/`, `/pricing/`, draft `/terms/` and `/privacy/`, `/account/`, full ZIP export/restore, durable billing status/cancel endpoints, and password-confirmed deletion (blocked while a checkout is pending confirmation). `backend/backups.py` builds and restores complete account archives, and `backend/cleanup.py` retries deferred external PDF deletions (`python run.py retry_pdf_deletions`). `backend/billing.py` implements provider-agnostic subscriptions with Razorpay, Lemon Squeezy, and Paddle webhook adapters, strict first-purchase `account_ref` matching (no email-only upgrades), unified checkout eligibility, `Payment under review` reconciliation (`python run.py resolve_billing_review`), Paddle's 5-second timestamp freshness check, and minimal `UnmatchedBillingEvent` records. `backend/models.py` defines `Library`, `Paper`, `StoredDocument`, `Review`, `UserVerification`, `Subscription`, `BillingEvent`, `PendingDocumentDeletion`, `CheckoutSession`, and `UnmatchedBillingEvent` (migrations `0001`–`0010`). `backend/plans.py` sets plan limits.

The default `data/` folder holds the SQLite database, uploaded files and a private session key. Git ignores this directory. Stop the server before making a full copy and keep the folder together. To use a different location, set `INDEXLEAF_DATA` to a private directory outside `app/`. Setting `INDEXLEAF_NO_BROWSER=1` skips opening a browser.

To test the local app with a separate PostgreSQL database and files on disk, install `psycopg[binary]` in the project environment. Set `INDEXLEAF_DB_NAME` to the database name and use the PostgreSQL connection variables `PGHOST`, `PGPORT`, `PGUSER` and `PGPASSWORD` as needed. The database must already exist. Changing the database starts a separate library. It does not transfer SQLite records. Use a separate `INDEXLEAF_DATA` directory for its files. The hosted profile uses PostgreSQL for PDF bytes by default and can use private object storage. Keep its database separate from local profiles.

Run checks and tests in the activated Python environment. On Windows you can use `.venv\Scripts\python.exe` in place of `python`. The JavaScript tests need Node.js 22 or newer. A GitHub Actions workflow in `.github/workflows/test.yml` runs both SQLite and PostgreSQL 16 checks on pull requests.

```sh
python run.py check
python run.py makemigrations --check --dry-run
python run.py migrate
python run.py test
node --test
```

To exercise the mobile review form and a signed-in PDF, comparison, report and backup workflow in Chromium, run the optional browser checks in a development environment with Python 3.11 or later.

```sh
python -m pip install playwright
python -m playwright install chromium
python run.py test backend.browser_smoke
```

Review API clients must send the latest integer `revision` in the JSON body when updating or deleting a review. A conflict returns HTTP 409. Save a local copy of the edits before reloading the latest review. Send the same revision when requesting a printable review report to check for intervening edits.

## Limits

- An `Indexleaf-1` library JSON backup contains citation details, notes and extracted text only. For PDFs, saved comparisons, collections, and reviews together, use the full account ZIP export in **Account settings** (`/account/`). Older JSON backup imports have a 30 MB limit.
- An `Indexleaf-Review-1` review backup contains setup, criteria history, search log, occurrences, records, study links, decision history and evidence. It remaps internal IDs on restore and omits original PDF binaries. Limit is 10 MB per review. The evidence table shows 50 reports per page. The evidence CSV covers all included reports.
- Imports allow 30 files per batch, 30 MB per file and 100 MB total. The personal paper limit depends on your plan. Libraries load into browser memory.
- PDF text extraction covers up to 400 pages per file. Scans without a text layer need OCR elsewhere. Check the source before quoting, especially for equations and papers with multiple columns.
- Online search returns up to 10 results per query from PubMed, Crossref, or OpenAlex. A 10-result preview is labelled partial when provider totals are higher or unknown.
- Phrase search is literal and case-insensitive. Compare and Insights show up to four excerpts per paper. Insights lists up to 30 matching papers.
- Paid plan previews (Starter `₹19` / `US$1`, Pro `₹79` / `US$3`, Researcher `₹149` / `US$6` per 30 days) have **no live billing or checkout active** until a provider is configured and sandbox-tested. Razorpay users must resolve checkout and end their subscription before deleting the account. Other provider accounts display a warning because account deletion does not cancel external billing. Generating a PRISMA diagram does not certify review quality.
- Local rate limiting and conflict detection use in-process locks and per-record `revision` counters; multi-worker hosting needs shared storage (e.g., Redis) and object storage (S3/R2) for PDFs.

## Third-party licenses

- **PDF.js** (`app/pdfjs/`): See `app/pdfjs/LICENSE`, `cmaps/LICENSE`, and `standard_fonts/LICENSE_*`.
- **Lucide icons** (`app/index.html` inline sprite): See `app/icons/LICENSE.txt`.
- **DM Sans and Lora fonts** (`app/fonts/`): See `app/fonts/DM-Sans-license.txt` and `app/fonts/Lora-license.txt`.
- **PRISMA 2020**: Flow diagram structure adapted from Page MJ et al., BMJ 2021;372:n71 (`https://www.prisma-statement.org/prisma-2020-flow-diagram`).
