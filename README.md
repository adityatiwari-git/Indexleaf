# Indexleaf

Indexleaf is a reading desk for research papers. Bring in a folder of PDFs or a list of references, take notes and compare studies side by side. You can use a guest library or register with an email and password.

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

## Where your library lives

| Mode | Where your work is saved | Who can see it |
| --- | --- | --- |
| Guest | IndexedDB in the current browser profile | Anyone using that profile at the same address |
| Registered | SQLite and PDF files under `data/` on the computer running Indexleaf | The signed-in account through the app. People with access to the files on disk can also read them. |

**Upgrading from v0.1.0**. Open the same address in the same browser profile. Your previous library is the guest library. Clearing site data removes guest records. If the examples open, choose **My library** at the bottom of the sidebar.

Choose **Register** to create a local account. Use a unique password of at least 10 characters. Registration signs you in and opens an empty personal library. **Log out** returns to your guest library. Every account has its own papers, notes, bookmarks, collections, trash and PDFs. Tabs in the same browser profile share a login. Save edits before switching accounts.

To copy guest records into an account, open the guest library, clear any filters and choose **Export**. Save an Indexleaf JSON backup. Log in, choose **Add papers** and select the backup. Open each citation and choose **Attach PDF** to restore the original file. The guest copy remains available. Keep backups and original PDFs private.

This build runs locally. It has no cloud sync, shared workspaces, email verification or email password recovery. A trusted operator who controls this computer can reset a local password with `python run.py changepassword reader@example.org` in the project environment, substituting the account's email. Keep the development server on your own machine.

## Try it with the practice papers

1. Click **Add papers** and select `examples/Field-A.pdf` and `examples/Field-B.pdf`. Both are fictional.
2. Open **Compare**, select both papers and search for `canopy`.
3. Save a note. Log out and log back in to check that the note is still there.
4. Import `examples/references.csv` and open **Duplicates** to inspect the flagged pair.

## What you can do

- Import PDFs, RIS, NBIB, BibTeX, CSV, TSV and Indexleaf backups. You can also paste references or add a citation by hand.
- Organise papers by collection, bookmark and reading status. Move papers to Trash and restore them later.
- Record the question, methods, findings and limitations of each study. Compare two to four papers and jump from a matching passage to the page in its PDF.
- Search titles, citation details and notes. In Compare and Insights, search for a phrase in extracted text. PDF.js extracts text in the browser. In account mode, the local server saves the text and the original PDF.
- Explore counts by year, journal, reading status and title terms. Review possible duplicates by DOI, PubMed ID or normalised title. You decide which records to keep.
- Export selected papers or the current view as CSV, RIS or an Indexleaf JSON backup.

## Code and tests

Start with [the study guide](ANTIGRAVITY.md). The interface uses plain HTML, CSS and JavaScript modules. `app/js/main.js` connects actions to `storage.js` for guests and `account.js` for signed-in readers. `backend/accounts.py` handles registration and login. Django handles password hashes, sessions, CSRF checks and logout. `backend/api.py` uses Django REST Framework to save account data and check paper ownership. `backend/models.py` defines the database tables.

The default `data/` folder holds the SQLite database, uploaded files and a private session key. Git ignores this directory. Stop the server before making a full copy and keep the folder together. To use a different location, set `INDEXLEAF_DATA` to a private directory outside `app/`. Setting `INDEXLEAF_NO_BROWSER=1` skips opening a browser.

For a separate PostgreSQL database, install `psycopg[binary]` in the project environment. Set `INDEXLEAF_DB_NAME` to the database name and use the PostgreSQL connection variables `PGHOST`, `PGPORT`, `PGUSER` and `PGPASSWORD` as needed. The database must already exist. Changing the database starts a separate library. It does not transfer SQLite records. Use a separate `INDEXLEAF_DATA` directory for its files.

Run tests in the activated Python environment. On Windows you can use `.venv\Scripts\python.exe` in place of `python`. The JavaScript tests need Node.js 22 or newer.

```sh
python run.py check
python run.py test
node --test
```

## Limits

- An `Indexleaf-1` backup contains citation details, notes and extracted text. It omits PDF binaries, empty collections, trash state and dismissed duplicate pairs. Backup imports have a 30 MB file limit.
- Imports allow 30 files per batch, 30 MB per file and 100 MB total. Each library holds up to 10,000 personal records including trash. Large libraries load into browser memory.
- PDF text extraction covers up to 400 pages per file. Scans without a text layer need OCR elsewhere. Check the source before quoting, especially for equations and papers with multiple columns.
- Phrase search is literal and case-insensitive. Compare and Insights show up to four excerpts per paper. Insights lists up to 30 matching papers.

## Third-party licenses

- **PDF.js** (`app/pdfjs/`): See `app/pdfjs/LICENSE`, `cmaps/LICENSE`, and `standard_fonts/LICENSE_*`.
- **Lucide icons** (`app/index.html` inline sprite): See `app/icons/LICENSE.txt`.
- **DM Sans and Lora fonts** (`app/fonts/`): See `app/fonts/DM-Sans-license.txt` and `app/fonts/Lora-license.txt`.
