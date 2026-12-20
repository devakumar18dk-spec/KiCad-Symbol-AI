<p align="center">
  <img src="assets/banner.svg" alt="KiCad Symbol AI" width="100%">
</p>

# KiCad Symbol AI

Give it a part number, the datasheet PDF and a few pinout images. It reads them, builds the pin list, and produces the
library files for your EDA tool: a **schematic symbol**, a **footprint** and a **3D model**. AI drafts the pins; you check and
correct them in an editor before anything is exported.

- **Backend:** Python, FastAPI, SQLite
- **Frontend:** Next.js 14, React, TypeScript, Tailwind, Konva (2D), three.js (3D)
- **Exports:** KiCad (`.kicad_sym`, `.kicad_mod`, `.step`), EAGLE / Fusion (`.lbr`), EasyEDA Standard (`.easyeda.json`)

## How a part is made

<p align="center"><img src="assets/pipeline.svg" alt="Upload, read, merge, verify, export" width="100%"></p>

1. **Upload** a part number, the datasheet PDF and 2-3 pinout images.
2. **Read**: OCR on the images, a parser for the datasheet's pin table, and (if you add a key) an AI vision model.
3. **Merge** the results into one pin list with confidence scores and warnings wherever the sources disagree.
4. **Verify** in the editor. The datasheet page sits next to the pins and the symbol redraws as you edit.
5. **Export** for your tool.

## What you get

<p align="center"><img src="assets/outputs.svg" alt="Symbol, footprint and 3D model of an 8-pin part" width="100%"></p>

The footprint comes from a generator that follows IPC-7351 land-pattern rules and covers 13 package families.
The 3D model is built from the footprint's pads, so the body, leads and pin 1 mark line up with the copper.

<p align="center"><img src="assets/exports.svg" alt="One part exported to KiCad, EAGLE and EasyEDA" width="100%"></p>

## Checks, and what they do not prove

<p align="center"><img src="assets/verification.svg" alt="Five checks with PASS, LOOK and NOT CHECKED states" width="100%"></p>

The editor's Export tab can download a **part sheet** (PDF): the footprint drawing, the pin table and one status line per
check above. A check that was not run says `NOT CHECKED`. The sheet never claims the part is verified against the datasheet,
because only you can do that. Always compare every pin and pad with the manufacturer's datasheet before ordering boards.

Limits worth knowing:

- The library-rule check covers only part of the KiCad Library Convention.
- The datasheet-drawing check works on vector PDF pages only, cannot catch a wrong pitch, and cannot confirm pin 1.
- 3D models are simple bodies with leads. They use typical heights unless the datasheet table gives the height.

## Everything in the toolbox

<p align="center"><img src="assets/toolbox.svg" alt="Footprint generator, datasheet reader, 3D models, calculators, library, batch, audit, team review, MCP server, KiCad helper" width="100%"></p>

## How it fits together

<p align="center"><img src="assets/architecture.svg" alt="Next.js front end, FastAPI back end with services, SQLite storage and optional AI providers" width="100%"></p>

The generators and the checks run on your machine. Only the optional AI reading step calls an outside service.

---

## Run it

### 1. What you need

| Tool | Version | Check with |
|---|---|---|
| Python | 3.10 or newer | `python --version` |
| Node.js | 18.17 or newer (LTS recommended) | `node --version` |
| An AI API key | optional | see "Add an AI key" |

Without a key you can still use the sample part, the footprint generator, the calculators and the audit page.

### 2. Start the backend

Open a terminal in the project folder.

**Windows (PowerShell)**

```powershell
cd backend
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements-demo.txt
copy .env.example .env
python -m uvicorn app.main:app --port 8000
```

**macOS / Linux**

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements-demo.txt
cp .env.example .env
python -m uvicorn app.main:app --port 8000
```

If PowerShell refuses to run the activate script, run `Set-ExecutionPolicy -Scope Process RemoteSigned` first, or use
`.venv\Scripts\activate.bat` from Command Prompt.

Check it: http://localhost:8000/api/health should answer `{"status":"ok", ...}`. The interactive API reference is at
http://localhost:8000/docs.

### 3. Start the frontend

Open a **second** terminal in the project folder.

```bash
cd frontend
npm install
npm run dev
```

Open **http://localhost:3000**.

### 4. Add an AI key (optional)

Edit `backend/.env` and fill in at least one of these, then restart the backend:

| Variable | Provider |
|---|---|
| `OPENAI_API_KEY` | OpenAI |
| `ANTHROPIC_API_KEY` | Anthropic |
| `GOOGLE_API_KEY` | Google |

With more than one key, extraction falls back to the next provider if one runs out of quota. A value can hold several keys
separated by commas. Other settings (database location, upload limits, accounts on or off) are listed in `backend/.env.example`.

### 5. Use it

1. Home page: enter a part number, upload the datasheet and pinout images (or load the sample part).
2. Editor: fix any pins the readers got wrong. Use the datasheet pane beside the table.
3. Footprint tab: generate the footprint from the datasheet, then the 3D model.
4. Export tab: download the bundle for your tool, the part sheet, and run the library check.

### Production build (optional)

```bash
cd frontend
npm run build
npm run start
```

Keep the backend running on port 8000. If it runs elsewhere, set `BACKEND_URL` for the frontend (see `frontend/.env.local.example`).

## Optional extras

| Extra | How |
|---|---|
| Better text reading from images | `pip install -r backend/requirements-ocr.txt` (large download) |
| Use the generator from an AI assistant (MCP) | `pip install -r backend/requirements-mcp.txt`, then run `python mcp_server.py` from `backend/` |
| Install parts straight into KiCad | see `kicad_plugin/INSTALL.txt` |

## Project structure

```
.
├── backend/
│   ├── app/
│   │   ├── main.py            application entry point
│   │   ├── config.py          settings read from .env
│   │   ├── database.py        SQLite connection
│   │   ├── models/            data models and request schemas
│   │   ├── routers/           HTTP endpoints (one file per feature)
│   │   ├── services/          the real work: extraction, generators, exporters, checks
│   │   │   └── vision_providers/   OpenAI, Anthropic, Google, with fallback
│   │   └── data/              package catalogue used by the footprint generator
│   ├── mcp_server.py          optional MCP server
│   ├── requirements*.txt
│   └── .env.example
├── frontend/
│   ├── app/                   pages: editor, footprints, calculators, library, batch, audit ...
│   ├── components/            UI pieces (canvases, panels, 3D views)
│   └── lib/                   API clients and shared helpers
├── kicad_plugin/              command-line installer for KiCad libraries
├── assets/                    images used by this README
├── uploads/  outputs/         created at run time (kept empty in the repo)
└── README.md
```

## Troubleshooting

| Problem | Fix |
|---|---|
| Page loads but every action fails | The backend is not running on port 8000. Start it (step 2). |
| `No vision AI provider is configured` | Add a key to `backend/.env` and restart the backend. |
| `pip install` fails | Use Python 3.10 or newer inside the virtual environment (`python --version`). |
| Port already in use | Stop the other program, or start with another port and set `BACKEND_URL` for the frontend. |
| Warnings about fonts in the frontend terminal | The typeface is fetched from Google Fonts. Without internet the page uses a system font; everything else works. |
