# PDF Overlay Editor MVP

This project is a Python desktop application for placing editable text and image overlays on top of an existing PDF and exporting the result as a new PDF.

## Features

- Open an existing PDF without modifying the original file.
- Navigate pages from a sidebar.
- Zoom the page preview from 25% to 400%.
- Click **Add Text**, then click the page to insert a draggable and resizable text box.
- Edit text boxes by double-clicking them.
- Format text with font family, size, bold, italic, color, and alignment.
- Insert images from a file or paste an image from the clipboard.
- Drag and resize image overlays.
- Delete selected overlays with the toolbar button or the Delete key.
- Export a new PDF with all overlays burned into the pages.

## Project Layout

- `main.py`: application entry point.
- `app/window.py`: main window, menus, dialogs, and clipboard integration.
- `app/pdf_document.py`: PDF loading, page rendering, and export using PyMuPDF.
- `app/canvas.py`: interactive page canvas with draggable and resizable overlay items.
- `app/objects.py`: JSON-serializable overlay models and coordinate helpers.
- `app/toolbar.py`: formatting and editing toolbar.
- `tests/`: minimal tests for coordinate transforms and overlay serialization.

## Setup

1. Create and activate a virtual environment.
2. Install dependencies:

```bash
pip install -r requirements.txt
```

3. Run the application:

```bash
python main.py
```

## Usage

1. Open a PDF from **File > Open PDF** or the toolbar.
2. Select a page from the left sidebar.
3. Use **Add Text** and click the page to place a text box.
4. Double-click a text box to edit its contents.
5. Use the toolbar to change font family, size, style, color, or alignment.
6. Use **Add Image** or **Paste Image** to place image overlays.
7. Drag or resize overlays directly on the page preview.
8. Export with **File > Export PDF** or the toolbar.

## Notes

- Overlay geometry is stored in PDF coordinate space so the same model is used for screen editing and export.
- The application uses built-in PDF-safe fonts (Helvetica, Times, Courier) during export for reliable embedding and fallback behavior.
- Encrypted PDFs are rejected with a clear error message in this MVP.

## Tests

Run the minimal test suite with:

```bash
pytest
```