# Changes

## 1.1.0

- Add PDF text search/replace dialog (`Ctrl+H` / `Ctrl+F`), detected text span editing with automatic underline preservation (`Ctrl+D`), Typewriter whiteout & text tool (`Ctrl+T`), and optional Word (`.docx`) export (`Ctrl+W` when `pdf2docx` is installed).
- Replace hardcoded personal font paths with cross-platform Thai/system font lookup (`fc-match` on Linux, Windows/macOS system fonts) and glyph-aware `choose_font_for_text()` so Latin/numeric replacements render cleanly alongside Thai text.
- Handle non-breaking space (`\xa0`) matching during PDF text replacement and escape HTML in detected span previews.
- Windows 10/11 x64 per-user Setup.exe (`GETEdit-1.1.0-windows-x64-setup.exe`) verified on Windows CI.

## 1.0.6

- Add per-user Windows 10/11 x64 Inno Setup installer with bundled Python/PySide6/PyMuPDF runtime and native Windows Qt install verification.

## 1.0.5

- Add selected-page Copy/Paste via toolbar and Ctrl+C/Ctrl+V.
- Paste after current page or into an empty document, with undo/redo.
- Document shortcuts in ? help; copy preserves the original page data in clipboard.

## 1.0.4

- Put shortcut/mouse guidance in the top-right ? help dialog, also opened by F1.
- Remove the instruction strip from the main document area.

## 1.0.3

- Add Redo button and Ctrl+Y / Ctrl+Shift+Z for undone page operations.
- New edits clear redo history; undo/redo preserve saved-revision tracking.

## 1.0.2

- Fix first-open failure from Nautilus: preserve caller directory and resolve absolute selections/file URIs before import.
- Launchers preserve the original working directory for relative filenames.
- Allow all filename extensions in picker, detect PDF/images by content and expand text/HTML/SVG/e-book/Office inputs using existing readers.
- Unsupported binary files report an error; no attachments or content-editing features were added.

## 1.0.1

- Shorter Thai command labels with guidance matched to grid/reading mode.
- Removed duplicate heading and reduced toolbar/status padding.
- Reading sidebar stays narrow on wide screens; thumbnail rows follow page aspect ratio.
- Landscape page grids use shorter tiles instead of portrait-sized empty space.

## 1.0.0

- Page-grid workflow: add files, drag one or several pages, remove pages and undo.
- Internal pointer drag works independently of the desktop's native drag protocol;
  insertion marker, edge scrolling and Escape cancellation are included.
- Import conversion runs in an isolated process; failed imports preserve the
  current document. Closing an active import asks before stopping its process tree.
- Lazy thumbnails and bounded preview resolution reduce memory use on large PDFs.
- Completed-file publication prevents partial output and overwriting existing files.
- Unsaved-change tracking stays correct after save and undo.
- Source distribution and launchers for Linux/Windows, AGPL-3.0-only license,
  regression checks and CI on both systems.
