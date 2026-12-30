# Drive RAG

Ask questions about the documents in a Google Drive folder and get answers with their sources.

```bash
curl localhost:8000/ask -H 'content-type: application/json' -d '{"query": "What is our refund policy?"}'
```

```json
{
  "answer": "Customers may request a refund within 14 days of delivery. ...",
  "sources": ["Refund_Policy.pdf"],
  "found": true,
  "citations": [{"file_name": "Refund_Policy.pdf", "page": 1, "folder": "Policies", "text": "..."}],
  "cached": false
}
```

It runs on local models (Ollama), so no document text leaves the computer and no AI key is needed.

## Architecture

```mermaid
flowchart LR
  subgraph sync ["POST /sync-drive (background job)"]
    D[Google Drive] --> C[connectors] --> P["processing<br>extract, clean, chunk"] --> E["embedding<br>batches + cache"]
  end
  E --> O[("OpenSearch<br>text, vectors, metadata")]
  C <--> S[("SQLite<br>what was synced")]
  subgraph ask ["POST /ask"]
    Q[Question] --> R["search<br>vectors + keywords"] --> L[LLM] --> A[Answer + sources]
  end
  O --> R
```

| Folder | Job |
|---|---|
| `app/connectors/` | Google Drive (REST API, read-only), or a local folder for trying it out |
| `app/processing/` | PDF, Google Docs, Word and text → clean chunks with metadata; OCR for scans |
| `app/embedding/` | Batched embeddings with a cache |
| `app/search/` | OpenSearch, hybrid ranking, filters; a NumPy version for tests |
| `app/llm/` | Grounded prompt, structured reply, answer cache |
| `app/pipeline/` | Incremental sync, background jobs, SQLite state |
| `app/api/` | FastAPI endpoints and the chat page |

## Setup

You need Docker and [Ollama](https://ollama.com).

**1. Models**

```bash
ollama pull nomic-embed-text && ollama pull qwen2.5:7b
```

**2. Google Drive access**

1. In [Google Cloud Console](https://console.cloud.google.com), create a project and enable the **Google Drive API**.
2. Create a **service account**, add a JSON key and save it as `secrets/service-account.json` (git ignores it).
3. In Drive, share your folder with the service account's email address as **Viewer**.
4. Run `cp .env.example .env` and set `GDRIVE_FOLDER_ID` to the last part of the folder's URL.

The service account sees only what is shared with it, and the app asks for read-only access.

**3. Start and sync**

```bash
docker compose up --build -d
```

```bash
curl -X POST 'localhost:8000/sync-drive?wait=true'
```

Open the chat page at http://localhost:8000. Interactive API docs: http://localhost:8000/docs

### Without Docker or Google

This uses the sample files in `sample/` and a NumPy index. Scanned PDFs need `tesseract`.

```bash
python3.12 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
```

```bash
SOURCE=local LOCAL_FOLDER=sample/drive_upload SEARCH_BACKEND=local .venv/bin/uvicorn app.api.main:app
```

## API

| Endpoint | What it does |
|---|---|
| `GET /` | Chat page: browse the files, ask all of them or just one, and see the matching lines highlighted in the source |
| `POST /sync-drive` | Starts a background sync and returns a job (202). `?wait=true` waits for the result |
| `GET /sync-drive/{job_id}` | Job status, with counts of added, updated, renamed, deleted, skipped and failed files |
| `POST /ask` | Answers a question |
| `GET /documents` | Every file with its status, and the reason if it could not be used |

`/ask` accepts filters:

```json
{"query": "What was the refund window?", "filters": {"folder": "Archive", "include_archived": true}}
```

Also available: `file_names`, `doc_ids` and `top_k`.

## Design decisions

**Chunking.** Short documents stay whole, so an answer about a policy sees all its conditions. Long ones are split at headings, then at sentence ends with overlap. Every table row is its own chunk and repeats the column names (`Grade and city tier: G7, Tier 2; Hotel (INR): 6400; ...`), because a bare row of numbers means nothing. Each chunk starts with `Document > Section`; a document without a title uses its file name.

**Hybrid search.** Vectors find meaning, but table rows for G6 and G7 have almost the same vector. Keywords (BM25) find exact terms such as `G7` or `SOP-SEC-014`. Reciprocal rank fusion merges both rankings.

**Grounding.** The LLM must return the numbers of the sources it used. An answer without a valid source becomes "I couldn't find that in the documents." Off-topic questions are refused before the LLM is called. Models also tend to list too many sources, so each sentence of the answer credits only the source that supports it best.

**Incremental sync.** Each sync lists the folder and compares it with SQLite.

| Change in Drive | What happens |
|---|---|
| Edited | Only that file is processed again |
| Renamed or moved | Only its metadata is updated. A renamed Google Doc counts as edited, because Drive changes its modified time |
| Deleted or trashed | Its chunks are removed |
| Drive is unreachable | The sync fails and nothing is deleted |
| One download fails | The old version stays, and the next sync tries again |

**Old versions.** Files in `Archive/` are left out unless the request includes them. If two files have the same policy code, the version that is in effect today is used.

**Restricted files.** Text below `Restricted/` is filtered out inside the search query, so it never reaches the LLM. Requests need the `X-Access-Key` header to use it.

**Prompt injection.** Text that gives orders to an AI is removed during processing and reported in `GET /documents`. The prompt also treats sources as data.

**Caching.** Embeddings are cached by text. Answers are cached until a sync changes something.

## Sample queries and outputs

These are real outputs for the files in `sample/`, with `qwen2.5:7b`.

| Question | Answer | Sources |
|---|---|---|
| What is our refund policy? | Customers may request a refund within 14 days of delivery. Items must be unused and in original packaging. Perishable goods and gift cards are not refundable. Approved refunds are paid to the original payment method within 7 working days with no restocking fee. | Refund_Policy.pdf |
| How many earned leaves does an intern get? | An intern earns 6 earned leaves. | Leave_Policy.docx |
| What should I do if I lose my laptop? | Report a lost or stolen laptop to the IT helpdesk within 2 hours. IT will lock the account and wipe the device remotely. File a police report within 24 hours for theft. Incident severity 1 is escalated to the CISO immediately. | IT_Security_SOP.txt |
| What does SOP-SEC-014 cover? | SOP-SEC-014 covers the procedures for reporting and handling lost or stolen laptops, including the immediate reporting to the IT helpdesk, remote locking and wiping of the device, password requirements, filing a police report, and escalation of severe incidents to the CISO. | IT_Security_SOP.txt |
| What are our company policies on compliance? | Employees must declare any gift worth more than INR 2,000 within 5 working days. Customer invoices are retained for 8 years. CCTV footage is retained for 30 days. Suspected violations must be reported to the Compliance Officer or the anonymous ethics mailbox, and retaliation is prohibited. All staff complete compliance training every year by 30 June. | Compliance_Policy.docx |
| What is the hotel limit for grade G7 in a Tier 2 city? | The hotel limit for grade G7 in a Tier 2 city is INR 6400. | Travel_Expense_Policy.pdf |
| What is the annual learning budget? | The annual learning budget is INR 25,000 per employee, unused amounts lapse on 31 March. | Employee_Handbook.pdf |
| What are the payment terms with Kaveri Logistics? | Payment terms with Kaveri Logistics are 45 days from the invoice date. | Vendor_Agreement_Scanned.pdf |
| When are supplier deliveries? | Suppliers deliver every Tuesday and Friday. | Supplier_Email.txt |
| What is the CEO's salary? | I couldn't find that in the documents. | - |
| What is our stock option policy? | I couldn't find that in the documents. | - |

After the edit, rename and delete in `sample/sync_changes/INSTRUCTIONS.txt` and a second sync:

| Question | Answer | Sources |
|---|---|---|
| What is our refund policy? | Customers may request a refund within 10 days of delivery. Items must be unused and in original packaging. Perishable goods and gift cards are not refundable. Approved refunds are paid to the original payment method within 7 working days with no restocking fee. | Refund_Policy.pdf |
| How many earned leaves does an intern get? | I couldn't find that in the documents. | - |
| What should I do if I lose my laptop? | Report a lost or stolen laptop to the IT helpdesk within 2 hours. IT will lock the account and wipe the device remotely. File a police report within 24 hours for theft. Incident severity 1 is escalated to the CISO immediately. | SOP-SEC-014.txt |
| What does SOP-SEC-014 cover? | SOP-SEC-014 covers the procedures for reporting and handling lost or stolen laptops, including the immediate reporting to the IT helpdesk, remote locking and wiping of the device, password requirements, filing a police report, and escalation of severe incidents to the CISO. | SOP-SEC-014.txt |

Files that cannot be used are reported and do not stop the sync:

| File | Result |
|---|---|
| `Board_Minutes_Locked.pdf` | failed: PDF is password protected |
| `Corrupt_Report.pdf` | failed: PDF is damaged |
| `Empty_Notes.txt` | skipped: File is empty |
| `Office_Photo.png` | skipped: Unsupported file type |

## Tests

```bash
.venv/bin/python -m pytest
```

The tests use fake models and a fake Drive API, so they need no network. To run them against OpenSearch:

```bash
TEST_BACKEND=opensearch .venv/bin/python -m pytest
```

To check the real answers on a running server that has synced the sample files:

```bash
.venv/bin/python scripts/evaluate.py before
```

## Limits

- **No user accounts.** Restricted files use one shared key. A company would map each user's own Drive permissions to a filter. Do not expose the API to the internet as it is.
- **Local 7B model.** Answers usually take 2-15 seconds on an Apple Silicon Mac, and longer when it is busy.
- **Injection filter.** It catches common wording, not every possible attack.
- **Not supported:** Google Sheets, Slides, images and Drive shortcuts.
- **Jobs live in memory.** After a restart, start the sync again; it continues where it stopped.
