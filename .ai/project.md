# KiCad Symbol AI

## Vision

KiCad Symbol AI is an AI-assisted schematic symbol generation platform for KiCad.

The application reduces the time required to create schematic symbols from datasheets by automatically extracting pin information from uploaded PDFs and pinout images, generating a draft symbol, and allowing the user to verify and edit the result before export.

Human verification is mandatory before symbol generation.

## Phase 1 MVP Scope

### Included

* Enter component part number
* Upload datasheet PDF
* Upload 2-3 pinout images
* Extract pin information using OCR and AI
* Generate a draft schematic symbol
* Interactive verification editor
* Export valid `.kicad_sym` file
* Download generated symbol

### Excluded

* User accounts
* Cloud synchronization
* Footprint generation
* 3D models
* Multi-user collaboration
* Marketplace or library sharing

## Primary User Flow

1. User enters part number
2. User uploads datasheet PDF
3. User uploads pinout images
4. Backend extracts text and pin data
5. AI merges and validates pin information
6. Symbol preview is generated
7. User verifies and edits pins
8. User approves symbol
9. System exports `.kicad_sym`
10. User downloads file

## Success Criteria

* Generate a valid KiCad symbol for common ICs with 8-64 pins
* User can correct any AI mistakes before export
* Exported file opens in KiCad without errors
* End-to-end workflow completes in under 60 seconds for typical components
