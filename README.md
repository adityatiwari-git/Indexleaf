# Indexleaf

Indexleaf is a lightweight research paper library and reading desk. It lets you save citations, attach PDFs, keep structured reading notes, search across paper text, compare studies side by side, and review possible duplicate records.

Version `0.1.0` runs completely in the browser with a small Python static server and local IndexedDB storage. No external packages, API keys, or accounts are required.

## Current features

- **Library management**: Add papers manually, paste references, or import PDF, RIS, NBIB, BibTeX, CSV, TSV, and Indexleaf JSON backup files (up to 30 files, 30 MB per file, 100 MB per batch). Organize records with collections, bookmarks, reading status (`Unread`, `Reading`, `Read`), sorting, filtering, grid/list views, and a trash folder.
- **PDF attachment and text extraction**: Attach PDFs directly to citations or import them as new records. Text is extracted locally in the browser using PDF.js (up to 400 pages per PDF) and stored separately from the binary PDF so note edits do not rewrite attachments.
- **Structured notes**: Record the research question, method, findings, limitations, and general notes for each paper.
- **Search and comparison**: Search library metadata and notes with accent-insensitive, cached matching. Compare 2 to 4 papers side by side and run literal, case-insensitive phrase searches across extracted PDF text with clickable page links.
- **Insights and duplicate review**: View paper counts by reading status, publication year, journal, and title terms (optionally scoped to a collection). Review candidate duplicate pairs matched by DOI, PubMed ID, or normalized title (12+ characters). Duplicates are never removed automatically.
- **Export and backup**: Export the current view or selected papers as CSV (with notes and formula-prefix quoting), RIS, or an `Indexleaf-1` JSON backup.
- **Built-in samples**: Includes 12 fictionalized/shortened sample citations kept separate from your personal library, plus practice files in `examples/`.

## Technology stack

**Current (`v0.1.0`):**
- Frontend: HTML, CSS, and vanilla JavaScript (ES modules)
- PDF parsing: Bundled PDF.js (`app/pdfjs/`), lazy-loaded on PDF import
- Storage: Browser IndexedDB (`papers`, `files`, and `settings` stores)
- Local server: Python standard library (`run.py`, `http.server`)
- Tests: Node.js built-in test runner (`node --test`)

**Planned backend stack (future phases):**
- Backend: Python and Django
- API: Django REST Framework
- Database: PostgreSQL

## Installation and running locally

### Requirements
- Python 3.9 or later
- A modern desktop or mobile browser
- Node.js 22 or later (optional, only for running automated tests)

### Start the app
1. Extract or clone the project folder (the folder containing `run.py`).
2. Start the local server:
   - **Windows**: Double-click `Start-Indexleaf.bat`, or run `py -3 run.py` in a terminal.
   - **macOS / Linux**: Run `python3 run.py`.
3. Open `http://127.0.0.1:8660/` in your browser.
4. Keep the terminal window open while using Indexleaf. Press `Ctrl+C` to stop.

Opening `app/index.html` directly from the filesystem can block JavaScript modules, so always start it through `run.py`.

### Run automated tests
```bash
node --test
```

No `npm install` step is needed.

### Quick tryout
1. Click **Add papers** and select `examples/Field-A.pdf` and `examples/Field-B.pdf` (both are fictional).
2. Open **Compare**, select both papers, and search for `canopy`.
3. Import `examples/references.csv` and open **Duplicates** to inspect the flagged pair.

## Project structure

```text
indexleaf/
├── .gitignore              # Git ignore rules for secrets, DBs, and private papers
├── ANTIGRAVITY.md          # Code study guide and walkthrough notes
├── README.md               # Project overview and usage guide
├── Start-Indexleaf.bat     # Windows launcher script
├── package.json            # Test script configuration (zero dependencies)
├── run.py                  # Local static HTTP server (127.0.0.1:8660)
├── examples/               # Fictional PDFs and CSV for testing imports
├── tests/                  # Automated tests (analysis and import logic)
└── app/
    ├── index.html          # App shell and inlined SVG icon sprite
    ├── covers.webp         # Sprite sheet for decorative sample covers
    ├── fonts/              # Bundled DM Sans and Lora fonts and licenses
    ├── icons/              # Brand logo SVG and Lucide license
    ├── style/              # Library and tool/dialog stylesheets
    ├── js/                 # Vanilla ES modules (storage, analysis, UI, PDF, import/export)
    └── pdfjs/              # Vendored PDF.js library, worker, fonts, and CMaps
```

## Current limitations

- **Local-only storage**: Data lives in IndexedDB inside a single browser profile on one origin. Different browsers, devices, or addresses have separate libraries. Clearing browser site data removes the library.
- **Single-user only**: No accounts, authentication, workspaces, or sharing.
- **Backup scope**: `Indexleaf-1` JSON backups are limited to 30 MB and omit original PDF binaries, empty collections, trash state, and dismissed duplicate pairs. Keep original PDFs separately.
- **PDF extraction**: Scanned PDFs without an embedded text layer cannot be searched. Complex layouts (multi-column text, equations, hyphenation, symbols) can affect extracted text, so check the original PDF before quoting.
- **Search behavior**: Phrase search is literal and case-insensitive (no stemming or fuzzy matching). Library search checks metadata and notes rather than full PDF text. Up to 4 excerpts are shown per paper in Compare/Insights, and Insights lists up to 30 matching papers.
- **Scale limits**: Maximum 10,000 records (including trash), 400 pages per PDF, 30 files per batch, 30 MB per file, and 100 MB per batch. Very large full-text libraries are loaded into browser memory and have not been load-tested.
- **Import coverage**: Supports common RIS, NBIB, BibTeX, CSV, TSV, and semicolon-delimited formats. Complex bibliographic entries should be verified against the source database.

## Future development

Development will proceed incrementally while keeping the existing frontend and local workflows intact:

1. **Django and PostgreSQL backend**: Introduce a Python/Django backend with Django REST Framework and PostgreSQL for persistent storage, migrations, and importing existing `Indexleaf-1` backups.
2. **Server-side file storage and search**: Move PDF storage out of browser IndexedDB, add server-side text extraction, and use PostgreSQL full-text search with pagination.
3. **Multi-user support**: Add authentication, workspaces, permissions, and shared collections.
4. **Additional hardening**: Add rate limiting, upload validation, automated backups, and optional OCR for scanned PDFs.

## Third-party licenses

- **PDF.js** (`app/pdfjs/`): See `app/pdfjs/LICENSE`, `cmaps/LICENSE`, and `standard_fonts/LICENSE_*`.
- **Lucide icons** (`app/index.html` inline sprite): See `app/icons/LICENSE.txt`.
- **DM Sans and Lora fonts** (`app/fonts/`): See `app/fonts/DM-Sans-license.txt` and `app/fonts/Lora-license.txt`.
