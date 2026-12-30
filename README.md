# C & L Tower

A web app for commercial and logistics work. It has two parts:

| Folder | What it is | Built with |
|---|---|---|
| `frontend/` | The web app | Next.js, React, TypeScript, Tailwind CSS |
| `backend/` | The service behind the **OCR AI Agent** tab | Python, FastAPI, PostgreSQL, Azure Foundry |

The OCR AI Agent reads uploaded documents (PDF, scans, photos, Excel, Word and more) and turns them into text
and fields that you can copy or send. The other tabs show sample data for now and work without the backend.

## What you need

- Windows (the database script is for Windows only)
- [Git](https://git-scm.com/)
- [Node.js](https://nodejs.org/) 20.9 or newer
- [uv](https://docs.astral.sh/uv/getting-started/installation/), which also installs Python if it is missing
- An Azure Foundry endpoint, key and model deployment, to read scans and photos. Without them, only files
  that already contain text can be read.
- Microsoft Office or LibreOffice, only if you want to upload Word or PowerPoint files

You do not need to install PostgreSQL. The setup below downloads it into the project folder.

## Install (once)

Use PowerShell.

**1. Clone the project**

```powershell
git clone https://github.com/alifarman007/commercial-and-logistics-tower.git
cd commercial-and-logistics-tower
```

**2. Set up the backend**

```powershell
cd backend
uv sync
copy .env.example .env
```

Open `backend/.env` and fill in the Azure values:

```ini
AZURE_FOUNDRY_ENDPOINT=your endpoint
AZURE_FOUNDRY_API_KEY=your key
AZURE_FOUNDRY_DEPLOYMENT=your deployment name
```

Then create the database (downloads about 390 MB):

```powershell
uv run python scripts/local_postgres.py setup
```

**3. Set up the frontend**

```powershell
cd ../frontend
npm install
copy auth.example.json auth.local.json
```

Open `frontend/auth.local.json` and fill in the secret and the people who may sign in. See
"Sign-in" in [frontend/README.md](frontend/README.md).

## Run

Open two terminals in the project folder and keep both open.

**Terminal 1: backend** (also starts the database)

```powershell
cd backend
uv run python scripts/dev.py
```

**Terminal 2: frontend**

```powershell
cd frontend
npm run dev
```

Now open <http://localhost:3000>. The API documentation is at <http://127.0.0.1:8000/docs>.

To stop, press `Ctrl+C` in each terminal. The database keeps running in the background. To stop it too, run
this in `backend`:

```powershell
uv run python scripts/local_postgres.py stop
```

## If something does not work

| Problem | What to do |
|---|---|
| Scans and photos are not read | Check the Azure values: run `uv run python scripts/check_azure.py` in `backend`. It makes two small paid requests. |
| The OCR AI Agent cannot reach the backend | Check that terminal 1 is still running. |
| A change in `.env` has no effect | Restart the backend. |
| Port 5432 is already used by another PostgreSQL | Change the port in `DATABASE_URL` in `backend/.env`, then run the database setup again. |

Everybody signs in with an email and a password. Admins see every tab, the others see Home and OCR AI Agent.

## Deploy normally on the office network

The production frontend runs as a Next.js process on HTTPS port 443 and is reachable from the office network at:

```text
https://172.24.0.20/
```

From the `frontend` folder, build and start it with:

```powershell
npm ci
npm run build
node server-https.mjs
```

The server binds to `0.0.0.0:443`. Windows Firewall must allow inbound TCP 443. The HTTPS certificate is local
and self-signed, so browsers may show a certificate warning. Ensure another process, such as Caddy, is not
already using port 443 before starting the portal.

The Docker deployment files remain available for a future container-based deployment.

## Pipeline architecture

```mermaid
flowchart LR
    U[Office users] -->|HTTPS :443| F[Next.js frontend]
    F -->|Same-origin /api/ocr proxy| A[FastAPI API]
    A -->|Create job| Q[(PostgreSQL job queue)]
    A -->|Store upload| S[(Persistent document storage)]
    W[Background OCR worker] -->|Claim and process jobs| Q
    W -->|Read/write files| S
    W -->|Digital extraction| D[PDF / Office / Spreadsheet parsers]
    W -->|Scans and photos| V[Azure Foundry vision model]
    D --> R[Layout assembly and results]
    V --> R
    R -->|Status and page data| Q
    F -->|Poll status and render pages| A
```

### Request and processing flow

1. A user opens `https://172.24.0.20/` and uploads a document through the Next.js frontend.
2. Next.js forwards OCR requests to the FastAPI service without exposing internal service details to the browser.
3. FastAPI stores the original file, creates a database job, and immediately returns a document ID.
4. The background worker claims queued jobs and selects the appropriate extraction pipeline.
5. Digital files are parsed locally. Scans and photos are sent to Azure Foundry for OCR and layout analysis.
6. Extracted pages, layout data, text, fields, and processing status are persisted.
7. The frontend polls the document status and renders pages as soon as they become available.

PostgreSQL stores job metadata and processing state. Persistent storage contains uploaded files and generated page
assets. The frontend is the only component exposed on the office network; the API, worker, database, and storage
remain internal to the host deployment.

## More details

- [backend/README.md](backend/README.md): settings, API, costs, tests
- [frontend/README.md](frontend/README.md): folders, design, common changes
