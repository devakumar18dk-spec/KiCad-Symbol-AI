# AI Extraction Pipeline

## Inputs

* Datasheet PDF
* Pinout images
* Part number

## Stage 1 - PDF Extraction

Use PyMuPDF to extract:

* text
* tables
* page images

## Stage 2 - OCR

Use PaddleOCR on pinout images to extract:

* pin numbers
* pin names

## Stage 3 - Vision Reasoning

Send images and extracted text to OpenAI.

Required output:
{
"pins": [
{
"number": "1",
"name": "VCC",
"side": "left"
}
]
}

## Stage 4 - Conflict Resolution

Merge:

* OCR output
* vision output
* datasheet text

Prefer datasheet text when conflicts occur.

## Stage 5 - Normalization

Convert to internal symbol schema and infer pin types.

## Output

Validated symbol JSON ready for preview generation.
