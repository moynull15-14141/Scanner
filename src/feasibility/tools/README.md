# Workspace-local OCR runtime (`src/feasibility/tools/`)

This directory holds the **workspace-local Tesseract runtime** that SCANER uses for
OCR on the owner's Windows PC. Its binaries are third-party redistributables and are
**deliberately not committed**; `.gitignore` tracks only this README.

Established in **SCANER-REC-02** to resolve **F-ENV-001** (no OCR engine available)
and **F-OCR-001** (engine discovery assumed a Linux layout).

## Why workspace-local and not system-wide

REC-02 requires explicit owner approval before any system-wide installation. The
owner approved a **user-scoped** install; `winget` silently ignored both
`--scope user` (exit 16, "No applicable installer found") and `--location`, and
installed system-wide into `C:\Program Files\Tesseract-OCR` with a non-writable
`tessdata` and no Bengali language data. That deviation was reported, and the owner
chose **"Revert to workspace-local"**. This directory is the result: it is owned by
the project, writable, version-pinned and independent of any system installation.

## Expected layout

```
src/feasibility/tools/
  README.md              <- the only tracked file
  tesseract-win/
    tesseract.exe        <- 5.4.0.20240606
    *.dll, *.exe         <- 89 entries total
    tessdata/
      eng.traineddata
      ben.traineddata    <- Bengali, 1,789,439 bytes
      osd.traineddata
```

`scaner.modules.ocr.engine` discovers this directory itself: it checks
`tesseract-win/` then `tesseract-root/`, and selects the Windows layout
(`<root>/tesseract.exe` + `<root>/tessdata`) or the POSIX layout
(`<root>/usr/bin/tesseract` + `<root>/usr/share/tesseract-ocr/5/tessdata`).
An explicit `SCANER_TESSERACT_BIN` always takes precedence.

## Recreating this directory

1. Obtain Tesseract 5.4.0 for Windows (UB-Mannheim build). On this machine the
   files were copied from an existing install:

   ```powershell
   Copy-Item -Recurse "C:\Program Files\Tesseract-OCR\*" `
     "D:\office\scaner\src\feasibility\tools\tesseract-win\"
   ```

2. Add Bengali language data (not shipped by the installer):

   ```powershell
   Invoke-WebRequest `
     -Uri "https://github.com/tesseract-ocr/tessdata/raw/main/ben.traineddata" `
     -OutFile "D:\office\scaner\src\feasibility\tools\tesseract-win\tessdata\ben.traineddata"
   ```

3. Verify:

   ```powershell
   & .\src\feasibility\tools\tesseract-win\tesseract.exe --version    # 5.4.0.20240606
   & .\src\feasibility\tools\tesseract-win\tesseract.exe --list-langs # ben, eng, osd
   ```

## Verified in REC-02

| Check | Result |
|---|---|
| `tesseract.exe --version` | 5.4.0.20240606 |
| `--list-langs` | `ben`, `eng`, `osd` |
| Bengali fixture `08_nid_bangla_clean.png -l ben` | PASS, 0.773 s |
| Same fixture `-l ben+eng` | PASS — reads both scripts (the product default) |
| Core workflow step 3 (OCR via API, `ben+eng`) | PASS, 3.2 s, 36 words |

## Outstanding owner action

`C:\Program Files\Tesseract-OCR` is still present on this machine. It is not used by
SCANER and nothing is blocked by it, but to complete the owner's "revert to
workspace-local" decision, run once from an **elevated** prompt:

```powershell
winget uninstall UB-Mannheim.TesseractOCR
```
