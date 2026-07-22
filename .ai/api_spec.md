# API Specification

## Health

GET /api/health

Response:
{
"status": "success",
"message": "ok",
"data": {}
}

## Upload

POST /api/upload

Form fields:

* part_number: string
* datasheet: pdf file
* images: image files[]

Response:
{
"status": "success",
"message": "files uploaded",
"data": {
"upload_id": "uuid"
}
}

## Extract

POST /api/extract/{upload_id}

Response:
{
"status": "success",
"message": "extraction complete",
"data": {
"symbol": {}
}
}

## Generate Symbol

POST /api/symbol/generate

Body:
{
"symbol": {}
}

Response:
{
"status": "success",
"message": "symbol generated",
"data": {
"symbol_id": "uuid",
"download_url": "/api/download/..."
}
}

## Download

GET /api/download/{symbol_id}

Returns:

* `.kicad_sym` file
