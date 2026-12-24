# Shiva: what each function supports

Shiva is **not** one mandatory workflow. Each function works on its own; the combined pipeline
(clean -> encrypt -> verify) is only a convenience. Users can run any single function.

| Function | Standalone use | Needs the others? |
|---|---|---|
| Check a PDF for hidden text | "Check" page | No |
| Check text for hidden characters | "Check" page | No |
| Clean metadata | "Clean metadata" button | No |
| Encrypt / decrypt | "Encrypt" / "Decrypt" buttons | No |
| Clean and encrypt | "Also encrypt" beside the "Clean metadata" button | Optional combination |

Status legend: **done** = in the current code, **later** = needs a bundled tool
or further work first, **no** = deliberately not supported (the file is refused or reported "not cleaned").

## Check for hidden text
PDF only, one file at a time, up to 256 MB. At most 300 pages and about 90 seconds are checked; pages beyond that are named as not checked.
| Input | Status |
|---|---|
| Text that is covered, not drawn, in the colour of its background, too small, outside the page or without a shape | found and listed; a copy without it can be saved |
| Very pale text | listed apart; stays in the copy unless you tick the box |
| Text that programs read differently from what the page shows (`/ActualText`) | listed; removed in the copy |
| Searchable text on a scanned page | shown, but it cannot be compared with the picture; removed in the copy |
| Redaction marks that were never applied | named |
| PDF with an owner password, a signature or an XFA form | checked only, no copy |
| PDF that needs a password to open | no |
| Word and other formats | later |

The copy is checked again before it can be saved. A page whose hidden and visible text cannot be separated becomes a picture in the copy, or no copy
is made; Shiva says so before you save. The empty space that removed text leaves can still show how long it was.

Not found, for example: a font that shows one letter and reads as another; a changed reading order; text cut to a thin strip or lost in a busy picture;
faint text drawn as shapes; anything another viewer draws differently. A file built to attack the program that reads it could make the check report nothing.

## Check text for hidden characters
A text file or pasted text, up to 5 MB. Files: UTF-8, or UTF-16 with a byte order mark; any name ending, for example `.txt`, `.md`, `.html` or program code.
A file that may be a PDF always goes to the check above.
| Input | Status |
|---|---|
| Text or data written in invisible characters (tag characters, variation selectors, invisible operators and similar) | found; shown decoded when Shiva can decode it; removed in the copy |
| Variation selectors behind Chinese characters that Shiva can't decode | listed apart; stay in the copy unless you tick the box, because names use them |
| Characters that change the reading order without need, several joiners in a row, control characters | found; removed in the copy |
| Invisible characters that also have normal uses, for example in Arabic, Khmer or Japanese, soft hyphens in words, or one at the start or end of a line | listed apart; stay in the copy unless you tick the box |
| Characters from private areas of fonts | listed apart; always stay |
| Comments, and hidden parts of a web page | not reported: only characters are checked |
| Formatting of pasted text | not checked: only the plain text |
| RTF, UTF-32, ISO-2022-JP and text that is not Unicode | no |

The copy keeps the encoding, the byte order mark and the line ends of a file, and is checked again before it is saved or copied. If the text is program
code or uses control characters, the copy can behave differently. In Hebrew, Arabic or Persian text, a copy without direction characters can read in
another order; Shiva warns before you make it when it removes such characters. The Check page reads the clipboard only when you press "Paste text" or Ctrl+V, and right after copying,
to confirm the copy. Pasted text is not written to a file.
Plain text is checked in the main program, not in the isolated helper process, because it is only compared character by character and not parsed.

Not found, for example: single hidden characters spread over a text in Persian, Hindi or Thai; look-alike letters; different kinds of spaces;
one hidden character after each emoji, symbol or number; characters written as codes, such as `\u200b` or `&#8203;`; hidden parts of a web page; instructions in plain sight.

## Encryption (age 1.4.0, bundled)
Format-independent: age encrypts a byte stream, so any file type works.
| Input | Status |
|---|---|
| Any single file, any size (streamed) | done |
| Folder (becomes `NAME.tar.age`, restored into a new folder) | done |
| Decrypt `.age` file / `.tar.age` folder archive | done |
| Password mode (scrypt) | done |
| Public-key recipients (`age1...`), several at once; decrypt with a key file (plain or password-protected) | done |
| Post-quantum recipients (`age1pq1`); one file never mixes post-quantum and standard keys | done |
| Create a key pair in the window (standard or post-quantum, optional password, read back after saving) | done |
| SSH public keys (ssh-ed25519, ssh-rsa of 2048 bits or more) as recipients | yes; not with post-quantum keys in one file |
| SSH private keys to decrypt, ecdsa and hardware SSH keys, plugin and hardware age keys, armored output | no |
Not supported: files you cannot read, cloud placeholders that are not downloaded, links/junctions inside folders
(refused with a reason).

## Metadata cleaning
Never copies an unsupported file through silently. Unsupported = refused or reported "not cleaned".
A file is read into memory whole, so a file larger than 256 MB is reported "not cleaned". Parsing runs in a
helper process with a memory limit, isolated by Windows where that is possible (see the README, Limits).
| Format | Status | Method |
|---|---|---|
| JPEG | done | default: decoded and saved again (quality 90, Exif rotation applied to the pixels, full colour detail kept when the original was 4:4:4 or CMYK, otherwise 4:2:0); this removes the unseen edge blocks, the compression tables and bytes inserted between or after the coded image data; the check compares size, colour mode and similarity, so the pixels are not identical to the original. Option "keep the image data as it is": lossless segment strip with a pixel-equality check, which also keeps those unseen parts (bytes after the last block, before restart markers, unused tables). In both modes data hidden inside the image coefficients (steganography) is not reliably destroyed |
| PNG (incl. 16-bit, APNG) | done | chunk whitelist, pixel-equality check |
| PDF | done | pikepdf, user picks categories, content-stream and resource check; optional "flatten pages to images" (pypdfium2, 150 DPI JPEG pages, max 200 pages) removes covered text but makes text unsearchable and drops links, bookmarks and forms; checked by structure plus a rendering comparison |
| GIF | done | block whitelist, all-frames pixel check; text extensions and trailing data count as content changes; the image data is copied unchanged |
| WEBP | done | default: decoded and saved again (lossless sources rebuilt pixel for pixel, lossy at quality 90 with a similarity and transparency check; animations keep frames, durations and loop; mixed lossy/lossless animations and images over 40 Mpx, and animations whose consecutive frames are identical, are refused; colour hidden under fully transparent pixels is cleared); the "keep the image data as it is" option uses the chunk whitelist and copies the image chunk unchanged, so bytes hidden inside it are not detected |
| TIFF | done | every page rebuilt from its decoded pixels and saved with Deflate compression. Tags of the original are not copied (Exif, GPS, XMP, IPTC, camera, date and private tags, print resolution, map georeferencing); only a colour profile you choose to keep and the colours of a palette carry over. Rotation from the orientation tag is applied to the pixels and reported as a change; a rotation given only in XMP is refused. Preview pages are removed; colour under fully transparent pixels is cleared. The output's pixels and pixel format are compared with the original's; the same decoder reads both, so a decoding error would not show up. Accepted: bilevel, 4, 8 or 16-bit grey, 8-bit grey with alpha, palette (colours are reduced to 8 bits per channel and may differ by one step in 256), 8-bit RGB, RGBA and CMYK. Refused: Photoshop layers, 16-bit colour, associated alpha and other extra channels, planar, tiled, BigTIFF, camera RAW, files with camera maker data, 16-bit white-is-zero grey, other compressions, and more than 500 pages or 100 megapixels in all pages together. Damaged fax or JPEG-compressed data may decode without an error; the damaged image is then kept. A TIFF inside a ZIP or Office file is not cleaned: it is handled like any other member that can't be cleaned |
| MP3, FLAC, OGG, Opus | done | byte-level tag removal (ID3v1/v2, APEv2, Lyrics3, FLAC blocks, Vorbis comments), audio-payload hash check; M4A/MP4 not supported |
| DOCX, XLSX, PPTX, ODT/ODS/ODP | done | port of mat2 office logic, in memory; per-category selection dialog (unticked = copied unchanged); comments, tracked changes and glossary count as content changes and are unticked by default; theme and numbering always kept; signed or encrypted files refused; embedded images cleaned (JPEGs follow the same mode as standalone files) |
| ZIP | done | images, audio, nested zips and office files inside are cleaned (office files inside ignore the category choice and are cleaned with every category); other members: refuse (default), omit or keep via options |
| WAV | done | byte-level RIFF chunk whitelist: only the format, fact and audio data chunks are kept, byte for byte (checked by hash). Removed: LIST/INFO tags, broadcast extension (bext), iXML, ID3, XMP, cart, DISP and padding. Cue points, sampler and instrument loop data, ACID data and cue labels are removed too and count as content changes. Up to 16 bytes after the container are removed and count as a content change. Refused: RF64/BW64 (over 4 GB), damaged or truncated files, more than 16 bytes after the container, data length unknown (streaming) |
| SVG | done | XML level, in memory; everything outside the SVG, XLink and XML namespaces is removed (Inkscape, Adobe, Sketch, Figma, Affinity, RDF, Dublin Core, licence data), plus `data-*` attributes, metadata elements, XML and CSS comments, processing instructions and the DOCTYPE. Images embedded as `data:` URIs (attributes, `url()` and style text) are cleaned with the image and audio cleaners and checked; nested SVG data is cleaned the same way (3 levels). A payload with no cleaner follows the same option as ZIP members (refuse by default, omit or keep). Kept: the title and description text and element ids (editors may store layer names there; they can carry free text). Refused: scripts, event attributes, any link or reference to something outside the file, foreign objects with content, a DOCTYPE with an internal subset (this includes entity declarations), compressed SVG |
| EPUB | done | port of mat2 epub logic plus more: authors, dates, rights, descriptive and calibre metadata (also inside EPUB 3 collections), extra identifiers, navigation-file author and generator, container metadata, bookmarks, operating-system leftovers, comments and generator tags in pages and CSS comments are removed; the book identifier is replaced with a random one (a reader may forget the reading position of that copy); the last-modified date is reset; images and audio inside, and images embedded as `data:` links in pages and CSS, are cleaned; fonts are copied unchanged. Title and language stay (they are the book's visible content). Members the book does not list, and members with no cleaner, follow the ZIP option (refuse by default). Refused: encrypted, signed or DRM books, and books whose fonts are scrambled with the identifier (not supported yet) |
| M4A/MP4/MOV/AVI/AIFF | later | needs bundled ffmpeg/ExifTool and a licence check of that binary |
| BMP, HEIC, AVIF, JXL, RAW | later | needs bundled ExifTool |
| HTML/CSS, torrent | later | port from mat2 |
| Encrypted/signed PDF, XFA-only PDF | no | refused |
| Anything else | no | reported "not cleaned" |
What cleaning does not cover (shown in the result): pixel-noise fingerprints, watermarks, visible text, file name, size,
and the new file's timestamps.

## Differences from MAT2
The Office, OpenDocument, ZIP and EPUB cleaners are ported from MAT2; the other formats are Shiva's own code. MAT2 does not run
on Windows (it needs GTK and Poppler). MAT2 behaviour as read in its source, November 2026:
| Format | MAT2 | Shiva |
|---|---|---|
| JPEG | Decodes and saves again at the encoder's default quality; lightweight mode only strips tags with ExifTool | See the JPEG row above; the "keep the image data" option is the closest to MAT2's lightweight mode |
| PNG, GIF | PNG decoded and written again; GIF cleaned with ExifTool only | Metadata chunks and blocks removed, image data copied unchanged |
| WEBP | Decoded and saved again | See the WEBP row above |
| PDF | Draws every page as a picture by default | You choose what to remove and the text stays searchable; flattening is an option |
| TIFF | Supported | See the TIFF row above |
| Video, HEIC | Supported | Not supported yet |
| SVG | Draws the file again through a rendering library, which also drops ids, titles and comments | Structure kept. Removed: metadata, editor namespaces, comments and embedded image metadata. Ids, title and description stay |
| EPUB | Removes the creator and similar fields, empties title and language, replaces the identifier | Also removes collection metadata, bookmarks and calibre data, and cleans embedded `data:` images; replaces the identifier; keeps title and language. Unlisted members follow the ZIP option |

## Generated passwords
The optional Generate window makes random words (EFF large word list) or random characters from the operating system's
random source, shows the bits of randomness, and does not keep the password. Pasting into the repeat field is allowed
(Settings can turn it off for a generated password). Copying asks Windows not to keep the password in clipboard history;
Shiva removes it from the clipboard after 30 seconds, or when it closes normally, if it is still there. A password file is
not labelled post-quantum: its resistance to guessing depends on the password. Opening a post-quantum file needs age 1.3.0 or later.
