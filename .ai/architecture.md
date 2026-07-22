# System Architecture

## High-Level Architecture

Frontend (Next.js)
↓
FastAPI Backend
↓
Extraction Pipeline
├── PDF Parser (PyMuPDF)
├── OCR Service (PaddleOCR)
└── AI Reasoning Service (OpenAI)
↓
Normalized Symbol JSON
↓
Symbol Generator
↓
KiCad Exporter
↓
Download

## Backend Layers

### API Layer

Handles HTTP requests and responses.

### Service Layer

Contains business logic.

### Extraction Layer

Parses PDFs, performs OCR, and invokes AI.

### Symbol Layer

Creates internal symbol representation and exports `.kicad_sym`.

### Storage Layer

Manages uploads and generated files.

## Frontend Modules

* Upload page
* Processing page
* Symbol preview page
* Interactive editor
* Download page

## Data Flow

1. Files uploaded
2. Stored in `uploads/`
3. Text extracted from PDF
4. Pin data extracted from images
5. AI resolves conflicts and returns structured JSON
6. Symbol preview generated
7. User edits JSON through UI
8. Final JSON exported to `.kicad_sym`
9. File stored in `outputs/`
10. Download returned to user

## Technology Stack

### Frontend

* Next.js
* React
* TypeScript
* Tailwind CSS
* shadcn/ui
* Konva.js or SVG

### Backend

* Python 3.12
* FastAPI
* Pydantic
* Uvicorn

### AI

* OpenAI API (vision + text)

### OCR

* PaddleOCR

### PDF

* PyMuPDF

### Storage

* SQLite
* Local filesystem
