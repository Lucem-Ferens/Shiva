# Shiva

![License: GPL-3.0-or-later](https://img.shields.io/badge/license-GPL--3.0--or--later-blue)
![Platform: Windows](https://img.shields.io/badge/platform-Windows-lightgrey)
![Status: early, 0.5.0](https://img.shields.io/badge/status-early%200.5.0-orange)

Check PDFs for text that people do not see, clean metadata, encrypt and shred files, from one small portable Windows window.

> **Early version (0.5.0). Do not use it on important files.** Expect defects and keep a separate copy of anything you
> process. See [Limits](#limits).

- **Check** a PDF for text that a program or an AI reads and a person does not see: covered, not drawn, in the colour of its background, too
  small or outside the page. Shiva lists it beside a picture of the page and can save a copy without it, checked again. The original is never changed.
- **Clean** metadata from copies of images, audio, PDF, Office and OpenDocument files and ZIP archives. Originals are never changed.
- **Encrypt** files and folders with [age](https://github.com/FiloSottile/age): a password, or recipients' public keys
  (standard, post-quantum, SSH). The unmodified official age programs do the encryption; the results are ordinary age
  files.
- **Shred** files and folders: one overwrite pass, then delete (best effort).
- Combine them when you want: clean and encrypt in one step, or encrypt the cleaned copies afterwards. Shredding after encryption happens only after a trial decrypt matches, and is off by default.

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

Third-party downloads are pinned by hash. Other parts, shredding among them, are Shiva's own code. Shiva has not been
independently audited, and these projects do not endorse it.

## Limits

Full list: [`docs/threat-model.md`](docs/threat-model.md).

- **Shredding is best effort.** On SSDs, NTFS (journal), shadow copies and cloud-synced folders, overwritten data can
  survive. Full-disk encryption is the stronger protection.
- **The check finds only what it looks for.** For example, it misses a font that shows one letter and reads as another, or a changed reading
  order. "No hidden text found" is about these checks only. Details: [`docs/formats.md`](docs/formats.md#check-for-hidden-text).
- **Cleaning removes only what it knows about.** Visible content, watermarks, pixel-noise fingerprints, file names, sizes
  and new timestamps stay. JPEG and WebP data hidden in the pixels is not reliably removed. Files over 256 MB are not cleaned.
- **Untrusted files:** a separate helper process reads them, isolated in a Windows app container: no network, and on NTFS drives
  only Shiva's program files and files that Windows opens to every app. It can still see the screen, recent file names and your user name, and open files on FAT or exFAT drives. When Windows can't isolate it, Shiva
  asks first; if you continue, the helper has your user's rights.
- **Passwords and unlocked keys** can stay in memory until Shiva closes, and other programs on your account can read them.
- **A lost password or key file cannot be recovered.**
- File names stay visible in the names of `.age` files.

## Build and contribute

Build and tests: [`docs/BUILDING.md`](docs/BUILDING.md). Bugs and questions: [issues](../../issues). Security problems,
privately: [`SECURITY.md`](SECURITY.md).

## License

GPL-3.0-or-later ([`LICENSE`](LICENSE)). The Office/ODF and ZIP cleaners are ported from [MAT2](https://github.com/jvoisin/mat2)
and keep their LGPL-3.0-or-later headers. Bundled components: [`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md).
