# OCR agent backend

Upload a document and get every page back as positioned, copyable text that looks like the source:
header at the top, body in the middle, footer at the bottom, with the lines, coloured areas, pictures
and tables of the original.

- **Digital files** (PDF with text, Excel, Word, PowerPoint, CSV, text) are read directly from the file, so
  the text is exact. This works without an Azure key.
- **Scans and photos** are read by the GPT-6.3 Astra deployment in Azure Foundry. The model supplies the words.
  Pixel analysis supplies the exact position, the ruling lines and the colours, finds text that was missed,
  and a second look corrects misread characters.

Built with FastAPI, PostgreSQL and SQLAlchemy. Runs natively on Windows; no Docker.

## Start

You need Python 3.12 and [uv](https://docs.astral.sh/uv/). In the `backend` folder:

```powershell
uv sync                                          # install the packages
copy .env.example .env                           # then fill in the three Azure values
uv run python scripts/local_postgres.py setup    # once: downloads PostgreSQL and creates the database
uv run python scripts/check_azure.py             # tests the key with two small real requests
uv run python scripts/dev.py                     # starts PostgreSQL, the API and the worker
```

Open <http://127.0.0.1:8001/docs> to try every endpoint in the browser.

After a reboot, `scripts/dev.py` is enough. If you already have a PostgreSQL server, skip
`local_postgres.py`, set `DATABASE_URL`, and run `uv run alembic upgrade head`.

Word and PowerPoint files need Microsoft Office or LibreOffice on the same computer; it is found automatically.

## Settings (`.env`)

| Setting | Meaning |
|---|---|
| `AZURE_FOUNDRY_ENDPOINT` | Endpoint of the Foundry resource. Any form shown in the portal works. |
| `AZURE_FOUNDRY_API_KEY` | Key of that resource. |
| `AZURE_FOUNDRY_DEPLOYMENT` | Name of the **deployment**, which can differ from the model name. |
| `OCR_REASONING_EFFORT` | `low`, `medium` (default), `high`, `xhigh`, `max`. Higher helps with bad scans and costs more. |
| `OCR_VERIFY` | Second look at every scanned page. Turning it off is faster and cheaper, but less accurate. |
| `OCR_EXTRACT_FIELDS` | Find label/value pairs such as *Invoice No → INV-1042*. |
| `OCR_PAGE_CONCURRENCY` | Pages read at the same time. Lower it if Azure reports rate limits. |
| `API_KEY` | When set, every document request needs it in the `X-API-Key` header. |
| `ALLOWED_HOSTS` | Without an `API_KEY`, the API answers only when it is called by one of these names. |
| `CORS_ORIGINS` | Web addresses that may call the API from a browser. |
| `SEND_FIELDS_URL` | Where the Send button delivers the selected fields. See [Sending fields](#sending-fields). |
| `SEND_FIELDS_HEADER` | One header line for the receiver, if it asks for a key: `Authorization: Bearer abc123`. |

All settings are explained in `.env.example`. Restart the service after a change.

> The service listens on this computer only. Before you open it to a network (`dev.py --host 0.0.0.0`), set
> `API_KEY`. Without a key the service only answers to the names in `ALLOWED_HOSTS`, and that is no protection:
> anyone who can reach the port can pretend to use such a name.

## API

Everything is below `/api/v1`. The exact request and response types are in `/openapi.json`, from which a
frontend can generate its types.

| Request | Result |
|---|---|
| `POST /documents` | Upload (`multipart/form-data`, field `file`). Answers `202` at once with the document's `id`. |
| `GET /documents` | List, newest first: `limit`, `offset`, `status`, `search`. |
| `GET /documents/{id}` | Status, pages and token usage. Poll this until the status is final. |
| `GET /documents/{id}/pages/{n}` | One page with its full layout: everything needed to redraw it. |
| `GET /documents/{id}/pages/{n}/image` | Picture of the source page, for a side-by-side view. |
| `GET /documents/{id}/assets/{asset_id}` | A logo, stamp, signature or photo from a page. |
| `GET /documents/{id}/html` | The whole document as one self-contained web page (`?page=n` for one page). |
| `GET /documents/{id}/text` | Plain text that follows the layout. |
| `GET /documents/{id}/file` | The uploaded file. |
| `POST /documents/{id}/reprocess` | Read it again, optionally with another `ocr_mode`. With `page`, only that page and the pages that failed. |
| `POST /documents/{id}/send` | Send selected fields to `SEND_FIELDS_URL`. Answers with the JSON that was accepted there. |
| `DELETE /documents/{id}` | Delete the document and all its files. |
| `GET /upload-rules` | Accepted file types and limits, for the upload form. |
| `GET /health` | Is the service working (`database`, `worker`), and is Azure configured? |

**Status:** `queued` → `processing` → `completed`, `partial` (some pages failed) or `failed`. Pages appear one
by one, and a page can be shown as soon as `has_layout` is true.

**`ocr_mode`:** `auto` (default) uses the text stored in digital files. `vision` has the AI read every page
from its picture; use it for a file whose own text is wrong.

`html` and `text` answer `409` as long as there is nothing to show yet.

**Errors** always look like `{"error": {"code": "file_too_large", "message": "..."}}`. The `code` never
changes; the `message` can be shown to the user.

## Drawing a page in a frontend

The quickest way is to put `/documents/{id}/html?page=n` into an `<iframe>`. It has no scripts, looks like the
source, and all its text can be selected and copied.

To draw it yourself, use `layout` from `GET /documents/{id}/pages/{n}`:

1. Make a box of `width` × `height` with the `background` colour. One unit is 1/72 inch (1 pt).
2. Draw `elements` from first to last. The order matters: later elements lie on top.

| `type` | Draw it as |
|---|---|
| `text`, `fit: "stretch"` | One line at `bbox.x`, `bbox.y + baseline`, stretched to exactly `bbox.width` (SVG `textLength`). The columns then line up even without the original font. |
| `text`, `fit: "box"` | Text inside a cell: place it with `align` and `vertical_align`, honour `wrap` and `clip`. |
| `line`, `rect`, `path` | Vector shapes with colour, width and style. |
| `image` | The picture at `url`. If `text` is set, those words are inside the picture; offer them for copying. |

`bbox` is the box before rotation. Turn it by `rotation` degrees clockwise around its centre.

3. For copying, use the meaning layer. Its entries point at the text elements by id:
   - `fields`: `key`, `label`, `value` and where the value is on the page.
   - `tables`: cells with `row`, `column`, spans and text.
   - `text`: the whole page as plain text.

`confidence` is empty for text taken directly from a file. For text read by the AI, a value below 0.7 means that
a person should check it.

`app/export/html.py` is a complete, working example of these rules.

If `API_KEY` is set, do not call the API from the browser, because the key would be visible there and `<img>`
and `<iframe>` cannot send it. Let the frontend's server pass the requests on and add the header.

The OCR AI Agent tab in `../frontend` does all of this: `src/features/ocr/page-view.tsx` draws the page, and
`src/app/api/ocr` passes the requests on.

## Sending fields

In the OCR AI Agent tab, people select fields and press Send. The backend then posts them as JSON to
`SEND_FIELDS_URL`:

```json
{
  "document_id": "6f1c2c1e-8a34-4c1f-9b51-2f0a7d9e4c11",
  "filename": "shipment.pdf",
  "sent_at": "2026-12-27T08:32:10Z",
  "fields": [
    { "page": 1, "key": "invoice_no", "label": "Invoice No:", "value": "INV-1042", "confidence": null },
    { "page": 2, "key": "container_no", "label": "Container No", "value": "MSKU 718204 5", "confidence": 0.98 }
  ]
}
```

To see it work before there is a real receiver:

```powershell
uv run python scripts/example_receiver.py        # shows every JSON that arrives
```

Set `SEND_FIELDS_URL=http://127.0.0.1:8100` in `.env`, restart the backend, and press Send.

For the program that receives the fields:

- Answer with a 2xx status once the fields are stored. Every other status, also a redirect, counts as refused.
  Without an answer within 20 seconds, or with `502` or `504` from a gateway in front of the program, the person
  is told that it is not sure whether the fields arrived.
- Nothing is sent a second time by itself. When a person sends a document again, `sent_at` tells which is newer.
- `page` counts from 1. In an Excel file, empty and hidden sheets have no page and a long sheet has several. The
  names are in `pages` of `GET /documents/{id}`.
- The AI chooses the names in `key`. They can differ between documents, and one name can appear several times.
- `label` is the name as it is printed. It is null when no separate name was found, and can then be part of
  `value`: `Invoice No. INV-1042`.
- `value` is the text as it is printed, also for amounts and dates. Line breaks are `\n`.
- `confidence` is explained above.

Before it sends, the backend compares every field with its stored result. If one is no longer the same because
its page was read again, or if the page is still being read, the answer is `409` and nothing is sent.

If this computer reaches the internet through a proxy and the receiver is in your own network, put its host into
the environment variable `NO_PROXY` of Windows (not into `.env`), and set `HTTP_PROXY` and `HTTPS_PROXY` there
too. With `NO_PROXY` alone, the proxy from the Windows settings is no longer used at all, also not for Azure.

## Cost, time and limits

Measured with GPT-6.3 Astra in December 2026, on synthetic shipping documents:

| Page | Azure cost | Time |
|---|---|---|
| A4 scan or photo, with the second look and fields | $0.18 to $0.41 | 40 to 75 seconds |
| Page of a digital file, fields only | $0.01 to $0.07 | 5 to 20 seconds |
| Page of a digital file with `OCR_EXTRACT_FIELDS=false` | nothing | about a second |

`GET /documents/{id}` shows the tokens that each document used. Pages are read at the same time, so ten scanned
pages do not take ten times as long.

What to expect:

- A scan can contain a misread character. Check fields with a `confidence` below 0.7, and always check amounts
  and account numbers that matter.
- On a scan it is hard to see whether very small print is bold, and very dark grey lines can come back as black.
- A line of text on a scan has one style. A single bold word in a regular line comes back regular.
- A font that is not installed where the page is shown is replaced by a similar one of the same width.
- Two tables side by side without any lines can be read as one.
- In old `.xls` files, conditional formatting is left out. The page then has a warning that says so.

## Folders

```
app/
  api/          HTTP endpoints
  core/         settings, errors, logging
  db/ models/   database connection and tables
  schemas/      the layout contract (layout.py) and API types
  services/     documents, stored files, sending fields
  extractors/   one reader per kind of file: PDF, spreadsheet, image, Office, text
  vision/       the AI agent: Azure client, prompts, pixel analysis, page assembly
  worker/       job queue in PostgreSQL and the processing of a document
  export/       HTML and plain text
alembic/        database migrations
scripts/        start, local PostgreSQL, Azure check, example receiver
tests/
```

Uploads and pictures are stored in `storage/`, the local PostgreSQL in `.local/`. Neither is committed.

## Tests

```powershell
uv run pytest
```

PostgreSQL must be running. The tests use their own database (`ocr_agent_test`) and a local stand-in for Azure
that speaks the real protocol, so they need no key and cost nothing.

## Problems

| What you see | What to do |
|---|---|
| `azure_not_configured` | Fill in the Azure values in `.env` and restart. |
| `azure_auth_failed` | The key does not belong to the endpoint. Copy both from the same resource. |
| `azure_deployment_not_found` | `AZURE_FOUNDRY_DEPLOYMENT` must be the deployment name shown in Foundry. |
| `azure_rate_limited` | Raise the deployment's quota in Foundry or lower `OCR_PAGE_CONCURRENCY`, then reprocess. |
| `content_filtered` | Azure's content filter blocked a page. An administrator can adjust it for the deployment. |
| Right look, but copied text is gibberish | The file has a faulty font. Upload it with `ocr_mode=vision`. |
| `send_not_configured` | Set `SEND_FIELDS_URL` in `.env` and restart. |
| `receiver_unreachable` | The log of the backend names the reason. `All connection attempts failed`: nothing accepts connections at that address and port. |
| `receiver_refused` | The number is the answer of the receiver, or of a proxy in between. `401` or `403`: check `SEND_FIELDS_HEADER`. `404` or `3xx`: check `SEND_FIELDS_URL`. |
| `receiver_no_answer` | Check at the receiver whether the fields arrived. If it happens at once, check whether the address needs `https://`. |
| `/health` answers `503` | PostgreSQL is not running: `uv run python scripts/local_postgres.py start`. |
