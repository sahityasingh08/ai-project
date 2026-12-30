# AI Project

Ask questions about the documents, images and video recordings in Google Drive and get answers with their sources.

**Demo video:** connecting Google Drive, choosing files, syncing, and asking questions.

https://github.com/user-attachments/assets/aa78dab3-5239-4db1-89bf-f7a064affabc

[Download the video](https://github.com/sahityasingh08/ai-project/raw/main/docs/demo.mp4) if it does not play.

![The start page: every file lies on a table as a sheet, a photo or a strip of film, above the question box](docs/start.jpg)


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
  D[Google Drive] --> C[connectors] --> P["processing<br>text, OCR, speech,<br>image descriptions"]
  P --> T["SentenceTransformers"] --> TI[("FAISS<br>text index")]
  P --> I["CLIP"] --> II[("FAISS<br>image index")]
  C <--> S[("SQLite<br>what was synced")]
  Q[Question] --> R["search<br>vectors + keywords + CLIP"] --> L["LLM, or vision model<br>with the real images"] --> A[Answer + sources]
  TI --> R
  II --> R
```

| Path | Job |
|---|---|
| `app/main.py`, `app/api/routes.py` | The FastAPI app and its endpoints; the page is `app/api/index.html` |
| `app/connectors/drive.py` | The shared folder (service account) and picked files (the person's own sign-in) |
| `app/processing/` | `document_processor.py` cleans and chunks, `extract.py` reads each file type, `images.py` describes images, `videos.py` transcribes speech and describes frames |
| `app/embedding/` | SentenceTransformers and CLIP; Ollama as an alternative |
| `app/search/vector_store.py` | FAISS with metadata, saved after every change; `opensearch.py` is optional |
| `app/llm/` | Grounded prompt, structured reply, answer cache |
| `app/pipeline/` | Incremental sync, background jobs, SQLite state, image and video files |

## Setup

**1. Models.** Install [Ollama](https://ollama.com), then:

```bash
ollama pull qwen2.5:7b && ollama pull qwen3-vl:4b-instruct
```

The embedding and speech models (about 1.5 GB) are downloaded on the first sync, which can take several minutes. 16 GB of memory is the practical minimum.

**2. Settings.** Run `cp .env.example .env`, then set up one or both ways to reach Drive. Both need a project in [Google Cloud Console](https://console.cloud.google.com) with the **Google Drive API** enabled.

*One shared folder (Sync button, `POST /sync-drive`)*

1. Create a **service account**, add a JSON key and save it as `credentials/service-account.json` (git ignores it).
2. Share your Drive folder with the service account's email address as **Viewer**.
3. Set `GDRIVE_FOLDER_ID` to the last part of the folder's URL.

*Choosing files in the page (Google Picker)*

1. Enable the **Google Picker API**.
2. Set up the **OAuth consent screen**: External, scope `drive.readonly`, and add your address as a test user.
3. Create an **OAuth client ID** of type Web application with the JavaScript origin `http://localhost:8000`. Set `GOOGLE_CLIENT_ID`.
4. Create an **API key**. Restrict it to the Google Picker API and to the website `http://localhost:8000`. Set `GOOGLE_API_KEY`.

`drive.readonly` is needed because the narrower `drive.file` scope does not open the files inside a picked folder. The access token stays in the page's memory, is sent only with a sync, and is never stored.

**3. Start.** With Docker:

```bash
docker compose up --build -d
```

Or without it (Python 3.12; OCR needs `tesseract`):

```bash
python3.12 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
```

```bash
.venv/bin/uvicorn app.main:app
```

Open http://localhost:8000. The page has no build step. To try it without Google, start it with `SOURCE=local LOCAL_FOLDER=sample/drive_upload`.

## Using it

![An answer with its source open beside it and the matching lines highlighted](docs/answer.jpg)

- **Choose files:** Add files > Connect Google Drive, pick files or whole folders, then Sync selected files. The app holds exactly what is in the list: remove a file and sync to take it out.
- **Documents:** PDF, Word, Google Docs, text, Markdown and JSON. Values in JSON that look like passwords or keys are left out.
- **Images:** JPG, PNG, WEBP, GIF, BMP, TIFF and HEIC are synced like documents. A new image takes several seconds, because the vision model describes it once.
- **Videos:** MP4, MOV, WEBM, MKV, AVI, MPEG and 3GP up to 500 MB (`MAX_VIDEO_MB`). Speech is transcribed and up to 8 frames are described. An answer opens the video at the right second.
- **The table:** every file lies on it as what it is: a stamped PDF, a sheet, a notepad, a photo print, a strip of film or graph paper for JSON. Drag files around, or click one to ask only that file. After an answer, a red thread runs from the file to its source.
- **Remove a file:** point at it in the list and click the cross. It stays in Google Drive, and "Put back" under "removed files" brings it back.
- **Sync numbers:** the left side counts files found, downloaded and processed while a sync runs, and keeps the numbers of the last one.
- **What is in there?** "What do these files contain?" gives one sentence about each file (up to 15).
- **Ask:** "Find images showing flowcharts", "What does the refund chart show for Q3?", "Does the refund flow diagram agree with the refund policy?"

## The same in n8n

`n8n/` holds two workflows that build a second question-answering pipeline on Qdrant, with every step visible. Import both files in n8n, then run them in this order:

1. **Load files** syncs Drive, gets the text of every file from the app, cuts it into chunks of about 900 characters with overlap, makes a vector of each chunk (`nomic-embed-text`) and saves them in Qdrant.
2. **Answer questions** has a chat. It finds the closest chunks, answers only from them with the file names, and says so when the files do not have the answer. **Try test questions** runs six at once.

They need n8n and Qdrant (port 6333) in Docker, `ollama pull nomic-embed-text`, and no saved credentials. The addresses are in the **Settings** step.

## API

| Endpoint | What it does |
|---|---|
| `GET /` | The page: search the files, ask all of them or just one, and open a source beside the answer with matching lines highlighted |
| `POST /sync-drive` | Starts a background sync and returns a job (202). `?wait=true` waits for the result |
| `GET /sync-drive/{job_id}` | Job status, with counts of added, updated, renamed, deleted, skipped and failed files |
| `GET /sync-drive/latest` | The running sync, or the last one, with its numbers |
| `POST /ask` | Answers a question |
| `GET /drive/config`, `GET /drive/selection` | Picker settings, and the files chosen last |
| `POST /drive/sync` | Syncs exactly the given `file_ids`, with the Google token in `X-Drive-Token` |
| `POST /search-images` | Finds images: `{"query": "a login page"}` |
| `GET /images/{file_id}` | Preview of a synced image |
| `GET /videos/{file_id}` | A synced video, in parts, so a player can jump to any second |
| `GET /documents` | Every file with its status, and the reason if it could not be used |
| `GET /documents/text` | The text of every readable file, for tools such as n8n |
| `DELETE /documents/{file_id}` | Takes a file out of the app. It stays in Drive, and syncs leave it out |
| `GET /documents/removed`, `POST /documents/{file_id}/restore` | The files that were taken out, and letting the next sync bring one back |

`/ask` accepts filters:

```json
{"query": "What was the refund window?", "filters": {"folder": "Archive", "include_archived": true}}
```

Also available: `file_type` (`document` or `image`), `file_names`, `doc_ids` and `top_k`. Each citation has a `type`, with an `image_url` for images, and a `video_url` and `time` (seconds) for videos.

## Design decisions

**Chunking.** Short documents stay whole, so an answer about a policy sees all its conditions. Long ones are split at headings, then at sentence ends with overlap. Every table row is its own chunk and repeats the column names (`Grade and city tier: G7, Tier 2; Hotel (INR): 6400; ...`), because a bare row of numbers means nothing. Each chunk starts with `Document > Section`; a document without a title uses its file name.

**Hybrid search.** Vectors find meaning, but table rows for G6 and G7 have almost the same vector. Keywords (BM25) find exact terms such as `G7` or `SOP-SEC-014`. Reciprocal rank fusion merges both rankings.

**Images.** A vision model writes a description, and its reading of the text is combined with Tesseract's. That text goes into the text index. CLIP vectors go into a separate index, because vectors of different models cannot be compared. The answering model gets the actual pictures, not only the descriptions.

**Videos.** Whisper turns the speech into text on this computer, and differing frames go through the same description step as images. Speech is cut into pieces of about 12 seconds that keep their start time. Copies of videos are kept in `DATA_DIR`, so the page can play them.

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

Questions about images, with `qwen3-vl:4b-instruct` and the files of `sample/images`:

| Question | Answer | Sources |
|---|---|---|
| Find the image containing a login page | The image containing a login page is portal_login.png. It shows an employee login portal with fields for work email and password, a sign-in button, and support options for password recovery and account lockout. | portal_login.png |
| Find images showing flowcharts | The images showing flowcharts are: architecture.png, which illustrates a document processing pipeline; and refund_flow.png, which details the refund approval flow. The refunds_chart.jpg is a bar chart, not a flowchart. | architecture.png, refund_flow.png |
| Explain the architecture diagram in my Drive | The architecture diagram shows a document processing pipeline starting from Google Drive, which extracts text, splits it into chunks, generates embeddings, and stores them in a vector index. The language model retrieves the best chunks from the index and generates an answer with sources. | architecture.png |
| What text is visible in the expense claim screenshot? | The screenshot shows the header 'Expense Claims / Claim 20418', the description 'Taxi, client visit in Pune', the amount 'INR 1,860', an error message 'Upload failed' with the code 'Error EXP-507: receipt is larger than 10 MB.', and a 'Try again' button. | expense_upload_error.webp |
| Find the image containing error EXP-507 | The image named expense_upload_error.webp shows an error message from an expense claims application with the text 'Error EXP-507: receipt is larger than 10 MB.' | expense_upload_error.webp |
| What does the refund requests chart show for Q3? | The chart shows 91 refund requests in Q3. | refunds_chart.jpg |
| Which quarter in the chart had the fewest refund requests? | Q4 had the fewest refund requests with 37. | refunds_chart.jpg |
| Find an image related to the refund policy document | refund_flow.png shows a flowchart titled 'Refund approval flow' that outlines the steps for processing a customer refund request, including eligibility checks, approval, payment, and notification. The flowchart begins with a customer asking for a refund, checks if the item is within 14 days and unused, and if approved, proceeds to finance payment within 7 working days and emails the customer. | refund_flow.png |
| Does the refund flow diagram agree with the refund policy on the number of days? | The refund flow diagram and the refund policy both state that refunds are processed if the item is within 14 days and unused, and that finance pays within 7 working days. | Refund_Policy.pdf, refund_flow.png |
| Which extension do I call if I am locked out of the portal? | Call IT on extension 4410 if you are locked out of the portal. | portal_login.png |
| Find a photo of a cat on a sofa | I couldn't find that in the documents. | - |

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

With the files of `sample/images` in the folder too, `scripts/evaluate.py images` checks image questions.

## Limits

- **No user accounts.** Restricted files use one shared key. A company would map each user's own Drive permissions to a filter. Do not expose the API to the internet as it is.
- **Local 7B model.** Text answers usually take 2-15 seconds on an Apple Silicon Mac. Image answers usually take 3-25 seconds, and over a minute when memory is short.
- **Videos take time.** A new video needs its transcription plus several seconds for each frame. Names are sometimes misheard; `WHISPER_MODEL=medium` hears better and is slower.
- **Injection filter.** It catches common wording, not every possible attack.
- **Not supported:** Google Sheets, Slides, Drive shortcuts, and pictures inside documents.
- **Jobs live in memory.** After a restart, start the sync again; it continues where it stopped.
