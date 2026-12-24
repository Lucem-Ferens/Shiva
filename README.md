# Shiva

![License: GPL-3.0-or-later](https://img.shields.io/badge/license-GPL--3.0--or--later-blue)
![Platform: Windows](https://img.shields.io/badge/platform-Windows-lightgrey)
![Status: early, 0.6.0](https://img.shields.io/badge/status-early%200.6.0-orange)

Check PDFs and plain text for what people do not see, clean metadata and encrypt files, from one small portable Windows window.

> **Early version (0.6.0). Do not use it on important files.** Expect defects and keep a separate copy of anything you
> process. See [Limits](#limits).

- **Check** a PDF for text that a program or an AI reads and a person does not see: covered, not drawn, in the colour of its background, too
  small or outside the page. Shiva lists it beside a picture of the page and can save a copy without it, checked again. The original is never changed.
- **Check text**, pasted or from a text file, for hidden characters: Shiva shows where they are and the text they carry when it can decode it,
  and can make a copy without them, checked again. Characters that also have normal uses stay unless you choose otherwise. The original is not changed.
- **Clean** metadata from copies of images, audio, PDF, Office, OpenDocument, EPUB and ZIP files. Originals are never changed.
- **Encrypt** files and folders with [age](https://github.com/FiloSottile/age): a password, or recipients' public keys
  (standard, post-quantum, SSH). The unmodified official age programs do the encryption; the results are ordinary age
  files.
- Combine them when you want: clean and encrypt in one step, or encrypt the cleaned copies afterwards. The files you list always stay where they are.

Supported formats: [`docs/formats.md`](docs/formats.md).

## Download

1. Get `Shiva-<version>-win64.zip` and `SHA256SUMS.txt` from [Releases](../../releases).
2. Compare `Get-FileHash Shiva-<version>-win64.zip` (PowerShell) with `SHA256SUMS.txt`.
3. Unzip anywhere and run `Shiva.exe`. No installer.

Needs 64-bit Windows 10 or newer. The program is **not code-signed**: SmartScreen or an antivirus may warn on first run.

## Built on

Shiva relies on established open-source projects where they fit:

| Project | Used for |
|---|---|
| [age](https://github.com/FiloSottile/age) | Encryption, decryption and keys |
| [pikepdf](https://github.com/pikepdf/pikepdf) with [qpdf](https://github.com/qpdf/qpdf) | PDF cleaning |
| [pypdfium2](https://github.com/pypdfium2-team/pypdfium2) with PDFium | Checking PDFs for hidden text, turning PDF pages into images |
| [Pillow](https://github.com/python-pillow/Pillow) | Reading and writing images |
| [MAT2](https://github.com/jvoisin/mat2) (code adapted) | Office, OpenDocument and ZIP cleaning |
| [EFF Large Wordlist](https://www.eff.org/dice) | Random-word passwords |
| [Qt for Python](https://doc.qt.io/qtforpython-6/) | The window |

Third-party downloads are pinned by hash. Other parts are Shiva's own code. Shiva has not been
independently audited, and these projects do not endorse it.

## Limits

Full list: [`docs/threat-model.md`](docs/threat-model.md).

- **Shiva does not delete your files.** After encrypting, the originals and cleaned copies are still there, not encrypted. Shiva overwrites
  and deletes only its own temporary files; on most drives, traces can survive. Full-disk encryption protects deleted data while the drive is locked.
- **The check finds only what it looks for.** In a PDF it misses, for example, a font that shows one letter and reads as another, or a changed reading
  order. In text it misses, for example, single hidden characters spread over Persian, Hindi or Thai writing or placed after emoji, symbols or
  numbers, characters written as codes, and look-alike letters.
  "No hidden text found" and "No hidden characters found" are about these checks only. Details: [PDF](docs/formats.md#check-for-hidden-text),
  [text](docs/formats.md#check-text-for-hidden-characters).
- **Cleaning removes only what it knows about.** Visible content, watermarks, pixel-noise fingerprints, file names, sizes
  and new timestamps stay. JPEG and WebP data hidden in the pixels is not reliably removed. Files over 256 MB are not cleaned.
- **Untrusted files:** a separate helper process reads them (except plain text, see below), isolated in a Windows app container: no network, and on NTFS drives
  only Shiva's program files and files that Windows opens to every app. It can still see the screen, recent file names and your user name, and open files on FAT or exFAT drives. When Windows can't isolate it, Shiva
  asks first; if you continue, the helper has your user's rights.
- **Plain text is not isolated.** PDFs are read in an isolated helper process. Plain text is checked in the main program, because it is only
  compared character by character and not parsed.
- **Passwords and unlocked keys** can stay in memory until Shiva closes, and other programs on your account can read them.
- **A lost password or key file cannot be recovered.**
- File names stay visible in the names of `.age` files.

## Build and contribute

Build and tests: [`docs/BUILDING.md`](docs/BUILDING.md). Bugs and questions: [issues](../../issues). Security problems,
privately: [`SECURITY.md`](SECURITY.md).

## License

GPL-3.0-or-later ([`LICENSE`](LICENSE)). The Office/ODF and ZIP cleaners are ported from [MAT2](https://github.com/jvoisin/mat2)
and keep their LGPL-3.0-or-later headers. Bundled components: [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md).
