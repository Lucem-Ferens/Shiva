"""Traditional Chinese (Taiwan) catalog: English source text -> translation. Basic version for testing the interface.

Conventions
- One key = one line or one sentence (the engine in shiva/i18n.py splits text into lines and sentences).
- %1, %2 ... are placeholders filled after translation; %T1 also translates the captured text (lists allowed).
- %U stands for a count such as "3 files" (the unit:* entries below give the noun); keys may contain it.
- Terms: 清理=Clean, 加密=Encrypt, 解密=Decrypt, 銷毀=Shred (覆寫並刪除), 密碼=password, 中繼資料=metadata.
- Never "安全刪除": shredding is best-effort (盡力而為).
Engine strings are imported from their modules wherever possible so the keys cannot drift."""
from __future__ import annotations

import re

from shiva import steps
from shiva.metadata import office, pdf

_SENT = re.compile(r"(?<=[.!?])\s+")
CATALOG: dict[str, str] = {}


def _add(en: str, zh: str) -> None:
    if en in CATALOG and CATALOG[en] != zh:
        raise ValueError(f"duplicate catalog key with a different translation: {en!r}")
    CATALOG[en] = zh


def _s(text: str, *zh: str) -> None:
    """A multi-sentence English text: one translation per sentence, in order."""
    parts = _SENT.split(text)
    if len(parts) != len(zh):
        raise ValueError(f"{len(parts)} sentences but {len(zh)} translations: {text[:60]!r}")
    for en, z in zip(parts, zh):
        _add(en, z)


def _many(pairs: dict[str, str]) -> None:
    for en, zh in pairs.items():
        _add(en, zh)


# ------------------------------------------------------------------ counts
_many({
    "unit:file": "%1 個檔案", "unit:item": "%1 個項目", "unit:character": "%1 個字元", "unit:original": "%1 個原始檔",
})

# ------------------------------------------------------------------ window, pages, controls (gui.py)
_many({
    "Clean metadata": "清理中繼資料", "Images, PDF, Office, audio, ZIP": "圖片、PDF、Office、音訊、ZIP",
    "Encrypt": "加密", "Files and folders": "檔案與資料夾",
    "Shred": "銷毀", "Overwrite and delete": "覆寫並刪除",
    "Settings": "設定", "Language and saved choices": "語言與已儲存的選擇", "About": "關於", "Version and licence": "版本與授權",
    "Apply": "套用", "Choose another language.": "選擇其他語言。", "Saved choices": "已儲存的選擇",
    "File lists are kept.": "檔案清單會保留。", "Results, options, passwords and keys are reset.": "結果、選項、密碼與金鑰都會重設。",
    "Version %1": "版本 %1", "(early version)": "（早期版本）", "Show third-party notices": "顯示第三方聲明",
    "Third-party notices couldn't be opened.": "無法開啟第三方聲明。", "See %1 in the program folder.": "請見程式資料夾中的 %1。",
    "Files can't be added here.": "這裡無法加入檔案。", "Choose Clean metadata, Encrypt or Shred.": "選擇「清理中繼資料」、「加密」或「銷毀」。",
    "This window keeps its language until you restart.": "重新啟動前，這個視窗會維持目前的語言。",
    "The settings file can't be deleted.": "無法刪除設定檔。",
    "The language is used for this run only.": "語言只在這次執行有效。", "The settings file can't be written.": "無法寫入設定檔。",
    "Clean": "清理", "Decrypt": "解密", "Shred originals": "銷毀原始檔",
    "Encrypt the cleaned copies": "加密清理後的副本",
    "Shred the originals after a verified encryption": "加密並驗證無誤後，銷毀原始檔",
    "Ready": "就緒",
    "Encrypt files": "加密檔案", "Decrypt .age files": "解密 .age 檔案",
    "&Add files...": "加入檔案(&A)...", "Add files": "加入檔案", "Add &folder...": "加入資料夾(&F)...",
    "Add folder": "加入資料夾", "Clear list": "清除清單", "Remove selected": "移除所選", "Show technical details": "顯示技術細節", "Old data of the original may stay on the drive.": "原始檔的舊資料可能留在磁碟上。", "More": "更多", "Language": "語言", "System default": "系統預設", "Not available yet.": "尚未提供。", "Reset saved choices": "重設已儲存的選擇", "Saved choices were reset.": "已儲存的選擇已重設。", "Saved choices could not be reset.": "無法重設已儲存的選擇。", "Clean file metadata, encrypt and decrypt with age, and shred files (best effort).": "清理檔案中繼資料、用 age 加密與解密，以及銷毀檔案（盡力而為）。", "Free software, licence GPL-3.0-or-later.": "自由軟體，授權為 GPL-3.0-or-later。", "Warning:": "警告：", "Failed:": "失敗：", "Result of the run": "執行結果", "Drop files to add them": "拖放檔案即可加入",
    "Folders can't be cleaned yet.": "目前還不能清理資料夾。",
    "Add files to clean": "加入要清理的檔案",
    "Drop files here.": "把檔案拖放到這裡。",
    "Images, PDF, Office/ODF documents, audio and ZIP are supported.": "支援圖片、PDF、Office/ODF 文件、音訊與 ZIP。",
    "Cleaned copies are saved next to the originals.": "清理後的副本會存放在原始檔旁邊。",
    "Add files or folders to encrypt": "加入要加密的檔案或資料夾",
    "Drop anything here. To open .age files, choose Decrypt above.": "可以把任何東西拖放到這裡。要開啟 .age 檔案，選上方的「解密」。",
    "Add files or folders to shred": "加入要銷毀的檔案或資料夾",
    "Items are overwritten and deleted. This can't be undone.": "項目會先覆寫再刪除，無法復原。",
    "Add .age files to decrypt": "加入要解密的 .age 檔案",
    "Drop files ending in .age here.": "把副檔名為 .age 的檔案拖放到這裡。",
    "You need the password or key file they were encrypted with.": "需要加密時使用的密碼或私鑰檔。",
    "Status": "狀態", "Name": "名稱", "Type": "類型", "Size": "大小", "Note": "備註", "Result": "結果",
    "Files in this list: status, name, type, size, note": "清單中的檔案：狀態、名稱、類型、大小、備註",
    "Results: status, name, result, size": "結果：狀態、名稱、結果、大小",
    "Details of the selected result": "所選結果的詳細資料", "Summary of the run": "執行摘要",
    "Show in folder": "在資料夾中顯示", "Copy results": "複製結果", "Results copied.": "已複製結果。",
    "Format settings": "格式設定",
    "Default settings": "預設設定",
    "image data kept as it is": "影像資料原樣保留", "rotation tag kept": "旋轉標記保留",
    "colour profile kept": "色彩描述檔保留", "colour detail reduced": "色彩細節降低",
    "uncleanable parts left out": "排除無法清理的部分", "uncleanable parts copied": "原樣複製無法清理的部分",
    "Image data will be kept.": "影像資料會原樣保留。", "Colour profile will be kept.": "色彩描述檔會保留。",
    "Parts that can't be cleaned will be left out.": "無法清理的部分會從副本排除。",
    "Parts that can't be cleaned will be copied as they are.": "無法清理的部分會原樣複製。",
    "Images (%U)": "圖片（%U）", "Images inside documents and archives": "文件與壓縮檔內的圖片",
    "Documents and archives (%U)": "文件與壓縮檔（%U）",
    "Also applies to pictures inside documents and archives.": "也適用於文件與壓縮檔內的圖片。",
    "After encrypting": "加密之後",
    "Tick \"Encrypt the cleaned copies\" first.": "先勾選「加密清理後的副本」。",
    "Available when you encrypt.": "加密時才能使用。",
    "JPEG: keep the rotation tag": "JPEG：保留旋轉標記",
    "Other Exif data is still removed.": "其他 Exif 資料仍會移除。",
    "Keep the colour profile": "保留色彩描述檔",
    "padding, compression tables and hidden bytes in the image data": "影像資料中的填充、壓縮表與隱藏的位元組",
    "JPEG re-encoded (lossy)": "JPEG 已重新編碼（有損）",
    "WebP re-encoded (lossy)": "WebP 已重新編碼（有損）",
    "hidden bytes in the image data": "影像資料內的隱藏位元組",
    "image rotated to match its Exif orientation": "圖片已依 Exif 旋轉方向轉正",
    "Changed: %T1": "已變更：%1",
    "JPEG and WebP: keep the image data as it is": "JPEG 與 WebP：原樣保留影像資料",
    "No re-encoding. Hidden bytes may stay.": "不重新編碼。隱藏的位元組可能保留。",
    "JPEG: reduce colour detail (smaller files)": "JPEG：降低色彩細節（檔案較小）",
    "Warning: hidden bytes and compression tables in the image data can stay.": "警告：影像資料中隱藏的位元組與壓縮表可能保留。",
    "Learn more": "了解更多",
    "Current page": "目前的頁面", "Shortcut: Ctrl+Enter": "快速鍵：Ctrl+Enter",
    "Add files (Ctrl+O)": "加入檔案（Ctrl+O）", "Add folder (Ctrl+Shift+O)": "加入資料夾（Ctrl+Shift+O）",
    "The picture itself is not touched, but the image data is copied as it is. It can "
    "still hold leftover pixels beyond the image edge (for example from cropping), "
    "compression tables that can identify the camera or program, and extra bytes "
    "inside the image data. Data hidden in the pixels themselves stays too.":
        "圖片本身不會被更動，但影像資料會原樣複製，因此可能仍留有超出圖片邊緣的殘餘像素（例如裁切後留下的）、"
        "可辨識相機或程式的壓縮表，以及影像資料內多餘的位元組。藏在像素本身的資料也會保留。",
    "By default, full colour detail is kept if the original had it. This option "
    "saves less colour detail instead; files get smaller and thin coloured lines "
    "may blur.":
        "預設會在原始檔具有完整色彩細節時保留。此選項改存較少的色彩細節，檔案較小，但細的彩色線條可能變模糊。",
    "When a part can't be cleaned": "有無法清理的部分時",
    "Don't clean the archive": "不清理該壓縮檔",
    "Leave the part out of the copy": "從副本排除該部分",
    "Copy the part as it is": "原樣複製該部分",
    "Warning: the cleaned copy won't contain the parts that can't be cleaned.": "警告：清理後的副本不會包含無法清理的部分。",
    "Encrypt files that can't be cleaned": "加密無法清理的檔案",
    "Their metadata stays.": "它們的中繼資料會保留。",
    "Save results in another folder": "將結果存到其他資料夾", "Folder for the results": "存放結果的資料夾",
    "Output folder": "輸出資料夾", "Choose folder...": "選擇資料夾...", "Choose output folder": "選擇輸出資料夾",
    "Output folder note": "輸出資料夾說明",
    "Choose the folder for the results": "選擇存放結果的資料夾",
    "Choose the folder for the results.": "選擇存放結果的資料夾。",
    "The output folder does not exist.": "輸出資料夾不存在。",
    "The output folder is inside a folder in the list. Choose another folder.": "輸出資料夾位於清單中的某個資料夾內。改選其他資料夾。",
    "Password": "密碼", "Show password": "顯示密碼",
    "Password warning": "密碼警告", "Password length": "密碼長度",
    "Repeat password": "再次輸入密碼", "Password match": "兩次密碼是否相符",
    "Why the button is disabled": "按鈕無法使用的原因", "&Cancel": "取消(&C)", "Cancel": "取消",
    "Cancel the run": "取消這次執行", "Back to list": "回到清單",
    "Items affected": "受影響的項目", "Why overwriting may not work here:": "覆寫在這裡可能無效的原因：",
    "(folder)": "(資料夾)", "Folder": "資料夾", "File": "檔案", "Counting...": "計算中...", "%N1 items": "%1 個項目",
    "✓ Done": "✓ 完成", "⚠ Warning": "⚠ 警告", "✗ Failed": "✗ 失敗", "– Skipped": "– 已略過",
    "⊘ Cancelled": "⊘ 已取消", "✗ Not fully shredded": "✗ 未完全銷毀",
    "Processed": "已處理", "Working...": "處理中...", "Waiting": "等待中", "Finishing...": "即將完成...",
    "Working on %N1 of %N2: %3": "正在處理第 %1 個，共 %2 個：%3", "%N1 s": "%1 秒", "Stops after the current item.": "目前這一項完成後停止。",
    "Wait for the current run to finish.": "等目前的執行完成。", "Nothing to do.": "沒有可以執行的事。",
    "%N1 added to %T2": "已將 %1 個項目加入「%2」", "%U added": "已加入 %U", "%N1 already in the list": "%1 個已在清單中",
    "Scanning %1 ...": "正在掃描 %1 ...",
    "'%1' is a name Shiva uses while restoring folders; rename it before archiving this folder":
        "「%1」是 Shiva 還原資料夾時使用的名稱；先改名，再封存這個資料夾",
    "%1: cannot be scanned (%T2); it will be reported as failed.": "%1：無法掃描（%2），會列為失敗。",
    "Cancelled. Nothing was changed.": "已取消，沒有任何變更。",
    "%T1 Nothing was changed.": "%1沒有任何變更。",
    'Drop anything here.': '把任何東西拖放到這裡。',
    "If you lose this password, the files can't be opened.": '密碼遺失就無法開啟檔案。',
    'Shredding starts only after a trial decrypt passes.': '通過試解密驗證後才會銷毀。',
    'Warning: %1': '警告：%1',
    'Needed to verify the encrypted files and to shred.': '驗證加密檔案與銷毀時需要。',
    'Needed to verify the encrypted files.': '驗證加密檔案時需要。',
    'English words: type them with an English keyboard.': '單字為英文，用英文輸入法輸入。',
    'Warning: other programs can read a copied password.': '警告：其他程式能讀取複製的密碼。',
    'Copying lets other programs read the password. Windows may also keep it in clipboard history (Win+V) or sync it to other devices. Shiva asks Windows not to, and removes the password from the clipboard after %1 seconds if it is still there.': '複製後，其他程式能讀取這個密碼。Windows 也可能把它保留在剪貼簿歷程記錄 (Win+V)，或同步到其他裝置。Shiva 會要求 Windows 不要這樣做；若密碼仍在剪貼簿中，會在 %1 秒後清除。',
    'Share the public key. Keep the key file private.': '公開金鑰給別人，私鑰檔自己保管。',
    'Designed to resist future quantum computers. Needs age 1.3.0 or later.': '設計用來抵抗未來的量子電腦。需要 age 1.3.0 以上。',
    'Short public key. Works with every age version.': '公開金鑰較短，任何版本的 age 都能用。',
    "Warning: if you lose the key file or its password, files encrypted only to this key can't be opened. Keep a backup.": '警告：遺失私鑰檔或忘記密碼，只加密給這把金鑰的檔案就無法開啟。要另外備份。',
    'Ticked categories will be removed.': '勾選的類別會移除。',
    "What this can't remove": '清理不到的內容',
    'What changes content': '會改變內容的項目',
    "Retry failed files...": "重試失敗的檔案...",
    "Cancelling after the current item...": "將在目前的項目處理完後取消...",
    "Closing after the current item...": "將在目前的項目處理完後關閉...",
    "Files that can't be cleaned are encrypted but their originals are never shredded.": "無法清理的檔案會被加密，但它們的原始檔絕不會被銷毀。",
    "%1 - not supported yet": "%1 - 目前尚不支援", "%1 (%N2 items)": "%1（%2 個項目）",
    "%1 (%N2+ items)": "%1（%2+ 個項目）",
    "No result. The state of this item is unknown. See details.": "沒有結果。無法確定此項目的狀態。請見詳細資料。",
})

# ------------------------------------------------------------------ dialogs (gui.py)
_many({
    "Choose what to remove from %1": "選擇要從 %1 移除的內容",
    "Categories found: %1. Ticked ones will be removed.": "找到的類別：%1。已勾選的會被移除。",
    "(changes content)": "（會改變內容）",
    'Items marked "changes content" alter what the PDF does or holds. Limits:': "標示「會改變內容」的項目會改變 PDF 的功能或內容。限制：",
    'Items marked "changes content" alter what readers of the document see.': "標示「會改變內容」的項目會改變讀者看到的文件內容。",
    "Unticked items are copied unchanged.": "沒勾選的項目會原封不動地複製。",
    "Images inside the document are cleaned too.": "文件內的圖片也會一併清理。",
    "Use these choices for all other PDFs (%1)": "對所有其他 PDF 套用這些選擇（%1 個）",
    "Use these choices for all other documents (%1)": "對所有其他文件套用這些選擇（%1 個）",
    "Use these choices": "使用這些選擇",
    "Remove content from the document?": "要從文件中移除內容嗎？",
    "The cleaned copy will not contain the items below.": "清理後的副本不會包含下列項目。",
    "Readers will no longer see them.": "讀者將看不到它們。",
    "Cleaning itself does not change the original.": "清理本身不會更改原始檔。",
    "The cleaned copy will be a new PDF in which every page is a picture of the original page.":
        "清理後的副本會是一份新的 PDF，其中每一頁都是原始頁面的圖片。",
    "Only what is visible on each page is kept, as pixels: text under an opaque box is gone, but anything faintly visible (a semi-transparent highlight, pale text) stays in the picture.":
        "每一頁只保留看得見的內容，並以像素形式存在：不透明方塊底下的文字會消失，但隱約可見的東西（半透明的標示、淡色文字）仍會留在圖片裡。",
    "Remove them": "移除",
    "Flatten pages to images?": "要把頁面轉成圖片嗎？",
    "Flatten pages": "轉成圖片",
    "Text can no longer be selected, copied or searched": "文字將無法再選取、複製或搜尋",
    "Links, bookmarks, form fields, attachments and comments are lost (visible comments stay as part of the picture)":
        "連結、書籤、表單欄位、附件與註解都會消失（看得見的註解會留在圖片裡）",
    "The file is usually larger, and small text may look less sharp": "檔案通常會變大，小字可能比較不清晰",
    "All other items in this list are removed too": "這份清單中的其他項目也會一併移除",
    "Save readable copies here?": "要把可讀的副本存放在這裡嗎？",
    "Results will be saved in %1.": "結果會存放在 %1。",
    "Unlike the originals, these copies are not encrypted.": "和原始檔不同，這些副本沒有加密。",
    "Save here": "存放在這裡",
    "Keep parts that cannot be cleaned?": "要保留無法清理的部分嗎？",
    "Parts of an archive or document that Shiva cannot clean will be copied unchanged.": "壓縮檔或文件中 Shiva 無法清理的部分會原封不動地複製。",
    "They may still contain personal metadata.": "它們仍可能含有個人的中繼資料。",
    "Cleaned files that contain such parts are marked in the results as 'NOT fully cleaned'.": "含有這類部分的清理結果會在結果中標示為「未完全清理」。",
    "Keep parts and clean": "保留這些部分並清理",
    "Encrypt %U without cleaning?": "要在不清理的情況下加密 %U嗎？",
    "Shiva can't clean these, so their metadata stays inside the encrypted files.": "Shiva 無法清理這些檔案，所以它們的中繼資料會留在加密檔案裡面。",
    "Their originals will not be shredded.": "它們的原始檔不會被銷毀。",
    "Encrypt anyway": "仍要加密",
    "%1: will also remove %T2 (changes content).": "%1：也會移除 %2（會改變內容）。",
})

# ------------------------------------------------------------------ ui_model.py: row notes, statuses, buttons
_many({
    "Checking...": "檢查中...", "Not found": "找不到", "Not supported": "不支援", "Not readable": "無法讀取",
    "Can't be cleaned": "無法清理",
    "File or folder not found.": "找不到檔案或資料夾。",
    "Not an .age file.": "不是 .age 檔案。", "Already encrypted.": "已加密。",
    "Add .age files.": "加入 .age 檔案。", "No files to encrypt in the list.": "清單中沒有可加密的檔案。",
    "Switch to Encrypt": "切換到加密", "Switch to Decrypt": "切換到解密",
    "Will be decrypted.": "會解密。", "Will be encrypted.": "會加密。",
    "Also inside a listed folder.": "同時也在清單中的資料夾內。",
    "Will be shredded.": "會銷毀。",
    "This is a whole drive.": "這是整個磁碟。", "Shred files or folders inside it instead.": "改為銷毀其中的檔案或資料夾。",
    "This is your user folder.": "這是您的使用者資料夾。",
    "This is a system folder.": "這是系統資料夾。", "Shred your own files instead.": "改為銷毀您自己的檔案。",
    "Shiva runs from this folder.": "Shiva 正從這個資料夾執行。", "Shred files somewhere else.": "改為銷毀其他位置的檔案。",
    "Not shredded: %M1 Nothing was changed.": "未銷毀：%1沒有任何變更。",
    "Windows would not list the hidden data streams of %R1 (error %N2).": "Windows 無法列出 %1 的隱藏資料流（錯誤 %2）。",
    "Already encrypted. Use Decrypt on the Encrypt page.": "已加密。到「加密」頁面使用「解密」。",
    "Online-only cloud file. Make it available offline first.": "僅存在雲端的檔案。先設為可離線使用。",
    "Can't be read (%T1).": "無法讀取（%1）。", "access denied": "存取被拒", "file error": "檔案錯誤",
    "Metadata stays if encrypted.": "加密後中繼資料仍會保留。",
    "Not supported yet.": "目前尚不支援。", "Not supported.": "不支援。",
    "Will be cleaned.": "會清理。", "Will be cleaned and encrypted.": "會清理並加密。",
    "Will be cleaned, then its original shredded.": "會清理，然後銷毀其原始檔。",
    "Will be encrypted, then its original shredded.": "會加密，然後銷毀其原始檔。",
    "Will be cleaned and encrypted, then its original shredded.": "會清理並加密，然後銷毀其原始檔。",
    "Cloud-synced folder: copies may stay online": "雲端同步資料夾：副本可能留在線上",
    "SSD: overwriting can't be guaranteed": "SSD：無法保證覆寫有效",
    "Removable drive: overwriting can't be guaranteed": "卸除式磁碟：無法保證覆寫有效",
    "Network drive: copies may stay on the server": "網路磁碟：副本可能留在伺服器上",
    "Drive type unknown": "磁碟類型不明",
    "File larger than %1 MB cannot be cleaned yet": "大於 %1 MB 的檔案目前還不能清理",
    # passphrase block
    "Enter a password.": "輸入密碼。", "Repeat the password.": "再次輸入密碼。",
    "Length: %U": "長度：%U",
    "⚠ Warning: short password. Use 8 or more characters.": "⚠ 警告：密碼太短。使用 8 個字元以上。",
    "✓ Passwords match": "✓ 兩次密碼相符", "✗ Passwords do not match": "✗ 兩次密碼不相符",
    "Shred the cleaned copies after a verified encryption": "加密並驗證無誤後，銷毀清理後的副本",
    "Shred the originals of the other files after a verified encryption": "加密並驗證無誤後，銷毀其他檔案的原始檔",
    "Encrypt copies...": "加密副本...",
    "Encrypt files...": "加密檔案...",
    "Include files that can't be cleaned": "一併加入無法清理的檔案",
    "Include files that can't be cleaned (%U)": "一併加入無法清理的檔案（%U）",
    "Warning: their metadata stays inside the encrypted files.": "警告：它們的中繼資料會留在加密檔案裡。",
    "Opens the Encrypt page with these files listed. Nothing is encrypted yet.": "開啟「加密」頁面並列出這些檔案。尚未加密任何檔案。",
    "This run saved 1 cleaned copy without encryption.": "這次清理儲存了 1 個未加密的副本。",
    "This run saved %N1 cleaned copies without encryption.": "這次清理儲存了 %1 個未加密的副本。",
    "Cleaned copy.": "清理後的副本。",
    "Not cleaned.": "未清理。",
    "Metadata stays.": "中繼資料會保留。",
    "A cleaned copy in the list could not be matched.": "清單中有一個清理後的副本對不上紀錄。",
    "Cleaned copies: %1": "清理後的副本：%1",
    "Shred 1 cleaned copy after encrypting?": "加密後要銷毀 1 個清理後的副本嗎？",
    "Shred %N1 cleaned copies after encrypting?": "加密後要銷毀 %1 個清理後的副本嗎？",
    "Shred cleaned copies": "銷毀清理後的副本",
    "Each cleaned copy is overwritten and deleted as far as the drive allows, once its encrypted file passes a trial decrypt.": "每個清理後的副本，會在其加密檔案通過試解密之後，在磁碟允許的範圍內被覆寫並刪除。",
    "Each item listed here is overwritten and deleted as far as the drive allows, once its encrypted file passes a trial decrypt.": "這裡列出的每個項目，會在其加密檔案通過試解密之後，在磁碟允許的範圍內被覆寫並刪除。",
    "A failed check keeps it.": "檢查失敗就會保留。",
    "Encrypt %U and shred %N1...": "加密 %U，並銷毀 %1 個...",
    "Shredding happens only after a result passes.": "銷毀只會在結果通過驗證之後進行。",
    "Shred cleaned copy": "銷毀清理後的副本",
    "Cleaned copy shredded (best effort).": "已銷毀清理後的副本（盡力而為）。",
    "Cleaned copy kept.": "已保留清理後的副本。",
    "Cleaned copy kept (not shredded; see details).": "已保留清理後的副本（未銷毀；請見詳細資料）。",
    "The cleaned copy may be partly overwritten.": "清理後的副本可能已被部分覆寫。",
    "Cleaned copy unchanged.": "清理後的副本未更動。",
    "Cleaned copy shredded (best effort): yes": "清理後的副本已銷毀（盡力而為）：是",
    "Cleaned copy shredded (best effort): not completely": "清理後的副本已銷毀（盡力而為）：未完全",
    "Cleaned copy: not shredded": "清理後的副本：未銷毀",
    "Original: not shredded": "原始檔：未銷毀",
    "Old data of the cleaned copy may stay on the drive.": "清理後副本的舊資料可能留在磁碟上。",
    "You can't undo this.": "這無法復原。",
    "A cleaned copy is inside a folder that would be shredded.": "有一個清理後的副本位於即將銷毀的資料夾內。",
    "Remove the folder from the list.": "從清單中移除該資料夾。",
    "Original kept: it changed after cleaning.": "已保留原始檔：它在清理之後被更動過。",
    "Cleaned copy kept: it changed after cleaning.": "已保留清理後的副本：它在清理之後被更動過。",
    "Shred it on the Shred page if you want it gone.": "若不想保留，到「銷毀」頁面銷毀它。",
    "Not shredded, cleaned copy kept": "未銷毀，已保留清理後的副本",
    "Cleaned.": "已清理。",
    "No unencrypted copy is saved. The originals are kept.": "不會儲存未加密的副本。原始檔會保留。",
    "No unencrypted copy is saved.": "不會儲存未加密的副本。", "The originals are kept.": "原始檔會保留。",
    "Used to verify the encrypted files and to encrypt to your own key.": "用來驗證加密檔案，以及加密給您自己的金鑰。",
    "Without your key file, the results are not verified.": "沒有您的私鑰檔，結果不會經過驗證。",
    "▾ Also encrypt": "▾ 並加密", "Clean and encrypt (menu)": "清理並加密（選單）", "Clean and encrypt...": "清理並加密...",
    "Next time, use \"Clean and encrypt...\" to save no unencrypted copy.":
        "下次改用「清理並加密...」，就不會儲存未加密的副本。",
    "%U can't be cleaned and will be skipped.": "%U無法清理，將略過。",
    # button labels
    "%U ready to clean.": "%U可清理。",
    "%N1 can't be cleaned.": "%N1 個無法清理。",
    "PDF and Office files may ask what to remove first.": "PDF 與 Office 檔案可能會先詢問要移除哪些內容。",
    "Clean %U": "清理 %U", "Encrypt %U": "加密 %U", "Decrypt %U": "解密 %U",
    "Encrypt %U and decrypt %N1": "加密 %U，並解密 %1 個", "Encrypt and decrypt %U": "加密並解密 %U",
    "Shred %U...": "銷毀 %U...",
    "Clean and encrypt %U": "清理並加密 %U",
    "Encrypt and shred %U...": "加密並銷毀 %U...", "Clean, encrypt and shred %U...": "清理、加密並銷毀 %U...",
    # reasons
    "Add files to clean.": "加入要清理的檔案。", "Add files or folders.": "加入檔案或資料夾。",
    "Checking the added items...": "正在檢查加入的項目...",
    "Add at least one file that can be cleaned.": "至少加入一個可以清理的檔案。",
    # standing notes
    "Cleaning removes known metadata only.": "清理只會移除已知的中繼資料。",
    "Watermarks, visible content, the file name and its dates are not changed.": "浮水印、可見內容、檔名與檔案日期都不會被更改。",
    "Shredding overwrites items and deletes them.": "銷毀會覆寫項目並將其刪除。",
    "Results are best-effort: SSDs, cloud sync, Windows shadow copies and the file system journal can keep traces.":
        "結果只能盡力而為：SSD、雲端同步、Windows 陰影複本與檔案系統日誌都可能留下痕跡。",
    "Full-disk encryption is the stronger protection.": "全磁碟加密的保護更強。",
    "If you lose this password, your files cannot be opened.": "如果遺失這個密碼，您的檔案就無法開啟。",
    "It cannot be recovered.": "這個密碼無法找回。",
    "Store it somewhere safe.": "把它存放在安全的地方。",
    "Each result is encrypted and verified by trial decrypt.": "每個結果都會加密並以試解密驗證。",
    "The cleaned copy is not encrypted.": "清理後的副本沒有加密。",
    # output folder notes
    "The output folder is cloud-synced (%1): readable copies will be uploaded and old versions may stay online.":
        "輸出資料夾會雲端同步（%1）：可讀的副本會被上傳，舊版本可能留在線上。",
    "The output folder is cloud-synced (%1): the encrypted files will be uploaded.":
        "輸出資料夾會雲端同步（%1）：加密檔案會被上傳。",
    "The output folder is on a network drive: the server and its backups may keep copies.":
        "輸出資料夾位於網路磁碟：伺服器及其備份可能保留副本。",
    "The output folder is on an SSD: readable copies you delete later cannot be reliably overwritten.":
        "輸出資料夾位於 SSD：您之後刪除的可讀副本無法被可靠地覆寫。",
    "The output folder is on a removable drive: it may be lost or read by others.":
        "輸出資料夾位於卸除式磁碟：它可能遺失，或被其他人讀取。",
    "Shiva could not tell what kind of drive the output folder is on.": "Shiva 無法判斷輸出資料夾位於哪一種磁碟。",
})

# ------------------------------------------------------------------ confirmation dialogs built by ui_model.shred_dialog_text
_many({
    "Shred %U?": "要銷毀 %U嗎？",
    "Shred %U after encrypting?": "加密後要銷毀 %U嗎？",
    "Shred %U after cleaning?": "清理後要銷毀 %U嗎？",
    "Shred": "銷毀",
    "These items will be overwritten and deleted.": "這些項目會先覆寫再刪除。",
    "Overwriting is best effort and can't be guaranteed.": "覆寫只能盡力而為，無法保證。",
    "This can't be undone.": "這無法復原。",
    "No copy is made and nothing is checked first.": "不會先建立副本，也不會先做任何檢查。",
    "After each file is cleaned, encrypted and verified by trial decrypt, its original is overwritten and deleted.":
        "每個檔案清理、加密並以試解密驗證之後，會先覆寫再刪除其原始檔。",
    "After each file is encrypted and verified by trial decrypt, its original is overwritten and deleted.":
        "每個檔案加密並以試解密驗證之後，會先覆寫再刪除其原始檔。",
    "If any check fails, the original is kept.": "只要有任何檢查失敗，就會保留原始檔。",
    "After each cleaned copy is saved and checked against the original, the original is overwritten and deleted.":
        "每個清理後的副本存檔並與原始檔核對之後，會先覆寫再刪除原始檔。",
    "If cleaning changes content in another way, that original is kept and the result says so.":
        "如果清理以其他方式改變了內容，該原始檔會被保留，結果中也會說明。",
    "JPEG and lossy WebP images, including those inside documents and archives, are re-encoded with a small loss of quality. Shiva keeps no copy of the original images.":
        "JPEG 與有損 WebP 圖片（包含文件與壓縮檔內的）會重新編碼，畫質會略有損失。Shiva 不會保留原始圖片的副本。",
    "Archives with parts left out lose those parts.": "有排除部分內容的壓縮檔會失去那些部分。",
    "Not cleaned, metadata stays: %1": "未清理，中繼資料會保留：%1",
    "Their originals are kept.": "會保留它們的原始檔。",
})

# ------------------------------------------------------------------ results
_many({
    "Done": "完成", "Warning": "警告", "Failed": "失敗", "Skipped": "已略過", "Cancelled": "已取消",
    "Not fully shredded": "未完全銷毀",
    "Not fully shredded.": "未完全銷毀。",
    "Verify by trial decrypt": "以試解密驗證", "Shred original": "銷毀原始檔", "Not started": "未開始",
    "Not shredded": "未銷毀", "Shredded (best effort)": "已銷毀（盡力而為）", "Not shredded, original kept": "未銷毀，已保留原始檔",
    "Done, some metadata not removed": "完成，部分中繼資料未移除", ":": "：", "Steps for %1": "「%1」的步驟",
    "Some items were already overwritten or deleted.": "有些項目已經被覆寫或刪除。",
    "Check what is left in %1.": "檢查 %1 中剩下的內容。",
    "Cancelled while shredding.": "銷毀途中已取消。",
    "Cancelled.": "已取消。", "Original unchanged.": "原始檔未更動。",
    "See details.": "請見詳細資料。",
    "The original may be partly overwritten.": "原始檔可能已被部分覆寫。",
    "Select the row for the reason.": "選取此列可查看原因。",
    "The default name already exists, so a number was added.": "預設檔名已存在，所以加上了編號。",
    "Not enough free space for the output.": "可用空間不足，無法寫入輸出。",
    "Free some space or choose another output folder.": "釋出空間，或改選其他輸出資料夾。",
    "The password doesn't match this file, or the file is damaged.": "密碼與此檔案不符，或檔案已損毀。",
    "Check the password and run again.": "檢查密碼後再執行一次。",
    "The .age file is unchanged.": ".age 檔案未更動。",
    "Shiva could not finish this item.": "Shiva 無法完成這個項目。",
    "Select the row for details.": "選取此列可查看詳細資料。",
    "Another program is using the file.": "檔案正被其他程式使用。",
    "Close that program and run again.": "關閉該程式後再執行一次。",
    "Windows denied access to the file or the output folder.": "Windows 拒絕存取檔案或輸出資料夾。",
    "Check the permissions or choose another output folder.": "檢查權限，或改選其他輸出資料夾。",
    "The output path is too long.": "輸出路徑太長。",
    "Readable temporary data may still be in %1.": "可讀的暫存資料可能仍在 %1。",
    "Shred or delete it yourself.": "自行銷毀或刪除。",
    "A temporary file with readable data was deleted without being overwritten.": "含可讀資料的暫存檔已刪除，但未覆寫。",
    "Still there: %R1": "仍存在：%1", "Deleted, not overwritten: %R1": "已刪除，未覆寫：%1",
    "A path inside this folder is too long to restore later.": "資料夾內有路徑太長，之後無法還原。",
    "Shorten the names inside the folder and run again.": "縮短資料夾內的名稱後再執行一次。",
    "A path inside this archive is too long for this output folder.": "封存檔內有路徑對這個輸出資料夾來說太長。",
    "Choose an output folder with a shorter path.": "改選路徑較短的輸出資料夾。",
    "Shorten the file name or choose an output folder with a shorter path.": "縮短檔名，或改選路徑較短的輸出資料夾。",
    "FAT or exFAT drive: Shiva checks the file less strictly before deleting it than on NTFS.":
        "FAT 或 exFAT 磁碟：Shiva 在刪除前對檔案的檢查比在 NTFS 上寬鬆。",
    "Shredding is not supported on this drive.": "此磁碟不支援銷毀。",
    "Turn off shredding, or use a file on a local NTFS, FAT or exFAT drive.": "關閉銷毀，或改用本機 NTFS、FAT 或 exFAT 磁碟上的檔案。",
    "Shiva shreds only files on local NTFS, FAT or exFAT drives.": "Shiva 只能銷毀位於本機 NTFS、FAT 或 exFAT 磁碟上的檔案。",
    "The item changed while Shiva was working.": "項目在 Shiva 處理期間已變更。",
    "Close any program that uses it and run again.": "關閉使用它的程式後再執行一次。",
    "Windows would not list this item's hidden data.":"Windows 無法列出這個項目的隱藏資料。",
    "This item has hidden data (NTFS data streams) that would not be encrypted, and shredding would destroy it.":
        "這個項目有隱藏資料（NTFS 資料流）不會被加密，銷毀時會一併被覆寫。",
    "Turn off shredding or remove the hidden data.": "關閉銷毀，或先移除隱藏資料。",
    "Windows would not apply the safety limits to the encryption helper, so it was stopped before it processed the file.":
        "Windows 未能對加密輔助程式套用安全限制，因此在它處理檔案前就已停止。",
    "Shiva left alone an item in %1 that is named like a leftover but is not one it can recognise.":
        "Shiva 沒有處理 %1 中一個名稱像殘留檔、但無法辨認是否為自己建立的項目。",
    "Check it, and shred or delete it yourself if you do not need it.": "檢查它；若不需要，自行銷毀或刪除。",
    "Left alone: %R1": "未處理：%1",
    "Check the item's permissions and run again.": "檢查這個項目的權限後再執行一次。",
    "The file changed during the run.": "檔案在執行期間被更動。",
    "Close any program that edits it and run again.": "關閉正在編輯它的程式後再執行一次。",
    "The trial decrypt did not match, so the encrypted copy was removed.": "試解密的結果不符，加密副本已移除。",
    "Run again.": "再執行一次。",
    "The output changed after it was verified.": "輸出在驗證後被更動。",
    "Delete it and run again.": "刪除它後再執行一次。",
    "The folder was decrypted but could not be renamed.": "資料夾已解密，但無法重新命名。",
    "The data is in the hidden folder named in the details.": "資料在詳細資料列出的隱藏資料夾內。",
    "Rename or move it.": "自行重新命名或移動它。",
    "Original may be partly overwritten.": "原始檔可能已被部分覆寫。",
    "The original may be partly overwritten. Check it before use. See details.": "原始檔可能已被部分覆寫。使用前先檢查。請見詳細資料。",
    "Check it before use.": "使用前先檢查。",
    "The output folder %1 already exists.": "輸出資料夾 %1 已存在。",
    "The output file %1 already exists.": "輸出檔案 %1 已存在。",
    "The output folder %1 already exists in %2.": "%2 中已有輸出資料夾 %1。",
    "The output file %1 already exists in %2.": "%2 中已有輸出檔案 %1。",
    "Rename or move it, or choose another output folder.": "重新命名或移走它，或改選其他輸出資料夾。",
    "Failed. Contains a part that cannot be cleaned. Original unchanged. Learn more":
        "失敗。內含無法清理的部分。原始檔未更動。了解更多",
    ("The file holds a part whose format can't be cleaned (named under Reason), so nothing was written. "
     "Under \"Format settings\", choose \"When a part can't be cleaned\" to leave such parts out of the copy "
     "or copy them as they are. Copied parts may still hold metadata."):
        "檔案內有格式無法清理的部分（名稱見「原因」），因此沒有寫出任何檔案。在「格式設定」的「有無法清理的部分時」，可以選擇從副本排除這些部分，或原樣複製它們。複製的部分可能仍含有中繼資料。",
    "Shredded (best effort).": "已銷毀（盡力而為）。",
    "See details for limits at this location.": "此位置的限制請見詳細資料。",
    "Part of the original may remain.": "原始檔可能還有一部分殘留。",
    "Decrypted to %T1.": "已解密並存為 %1。",
    "The .age file is kept.": "已保留 .age 檔。",
    "Encrypted and verified.": "已加密並驗證。",
    "Saved as %T1.": "已存為 %1。",
    "%1 in folder %2": "%1（位於資料夾 %2）",
    "Original kept.": "已保留原始檔。",
    "Nothing to remove.": "沒有可移除的項目。",
    "Nothing else to remove.": "沒有其他可移除的項目。",
    "No copy was saved.": "沒有儲存副本。",
    "No copy was saved because cleaning would not change the file.": "清理不會改變這個檔案，所以沒有儲存副本。",
    "Cleaning would not change the file.": "清理不會改變這個檔案。",
    "%1 already exists and was not overwritten.": "%1 已存在，沒有被覆寫。",
    "A number was added to the new name.": "新檔名已加上編號。",
    "That name already exists, so a number was added.": "該名稱已存在，所以加上了編號。",
    "Encrypted without cleaning (its metadata stays).": "未經清理就加密（其中繼資料會保留）。",
    "Cleaned, encrypted and verified.": "已清理、加密並驗證。",
    "Original shredded (best effort).": "已銷毀原始檔（盡力而為）。",
    "The original could not be fully shredded.": "原始檔無法完全銷毀。",
    "Original kept (not shredded; see details).": "已保留原始檔（未銷毀；請見詳細資料）。",
    "Not removed: %T1.": "未移除：%1。",
    "Warning in details.": "警告請見詳細資料。",
    "Limits apply: see details.": "有已知限制：請見詳細資料。",
    "Nothing was processed.": "沒有處理任何項目。",
    "%N1 done": "完成 %1 個", "%N1 warnings": "警告 %1 個", "%N1 warning": "警告 %1 個", "%N1 not fully shredded": "未完全銷毀 %1 個",
    "%N1 failed": "失敗 %1 個", "%N1 skipped": "已略過 %1 個", "%N1 cancelled": "取消 %1 個",
    "%N1 not found": "找不到 %1 個", "%U not found": "找不到 %U", "Previous results cleared": "先前的結果已清除",
    "%U not found and left out of the run.": "找不到 %U，已排除在本次執行之外。",
    "%N1 shredded (best effort)": "已銷毀 %1 個（盡力而為）",
    "All %U: %M1": "全部 %U：%1",
    "In %R1: %M2": "於 %1：%2",
    "In %R1 and %N2 more: %M3": "於 %1 及另外 %2 個：%3",
    "Traces of shredded items may remain: %1.": "已銷毀的項目可能留有痕跡：%1。",
    "on an SSD": "位於 SSD", "on a removable drive": "位於卸除式磁碟", "on a network drive": "位於網路磁碟",
    "in a cloud folder": "位於雲端資料夾", "on a drive of unknown type": "位於類型不明的磁碟",
    "stored compressed by Windows": "由 Windows 壓縮儲存", "stored as a sparse file": "以稀疏檔案儲存",
    "contains a file compressed by Windows": "內含 Windows 壓縮的檔案",
    "contains a sparse file": "內含稀疏檔案",
    "contains a file encrypted by Windows (EFS)": "內含 Windows 加密 (EFS) 的檔案",
    "stored encrypted by Windows (EFS)": "由 Windows 加密儲存 (EFS)",
    "Copies may stay online.": "副本可能留在線上。", "The server may keep copies.": "伺服器可能保留副本。",
    "Nothing was changed.": "沒有任何變更。",
    "Originals of cancelled items are unchanged.": "已取消項目的原始檔未更動。",
    "Check the items marked Not fully shredded.": "檢查標示為「未完全銷毀」的項目。",
    "Done.": "完成。",
    # detail lines
    "File: %R1": "檔案：%1", "Output: %R1": "輸出：%1", "Removed: %T1": "已移除：%1", "Not removed: %T1": "未移除：%1",
    "Note: %M1": "備註：%1", "Status: %T1": "狀態：%1", "Reason: %R1": "原因：%1",
    "Original shredded (best effort): yes": "原始檔已銷毀（盡力而為）：是",
    "Original shredded (best effort): not completely": "原始檔已銷毀（盡力而為）：未完全",
})

# ------------------------------------------------------------------ storage warnings and shred caveats (engine)
_s("This file is on an SSD: wear levelling means overwriting cannot be guaranteed. Shiva could not tell whether "
   "this drive is encrypted. Full-disk encryption is the stronger protection. Turn it on before saving sensitive files.",
   "這個檔案位於 SSD：因損耗平均(wear levelling)，無法保證覆寫有效。",
   "Shiva 無法判斷這個磁碟是否已加密。",
   "全磁碟加密的保護更強。",
   "儲存敏感檔案之前先開啟。")
_s("This file is on an SSD: wear levelling means overwriting cannot be guaranteed. Windows reports BitLocker on "
   "for this drive. It protects leftover data only while the drive is locked, such as when the computer is off "
   "(a locked screen does not count). Data written before BitLocker was turned on may not be covered.",
   "這個檔案位於 SSD：因損耗平均(wear levelling)，無法保證覆寫有效。",
   "Windows 回報這個磁碟已開啟 BitLocker 加密。",
   "它只在磁碟鎖定時（例如電腦關機）保護殘留資料；鎖定螢幕不算。",
   "開啟 BitLocker 之前寫入的資料可能不在保護範圍內。")
_s("This file is on an SSD: wear levelling means overwriting cannot be guaranteed. Windows reports no BitLocker "
   "encryption for this drive. Shiva does not check other encryption such as VeraCrypt. Full-disk encryption is the "
   "stronger protection. Turn it on before saving sensitive files.",
   "這個檔案位於 SSD：因損耗平均(wear levelling)，無法保證覆寫有效。",
   "Windows 回報這個磁碟沒有 BitLocker 加密。",
   "Shiva 不會檢查 VeraCrypt 等其他加密。",
   "全磁碟加密的保護更強。",
   "儲存敏感檔案之前先開啟。")
_add("This file is on a removable drive, which is often flash memory: overwriting cannot be guaranteed.",
     "這個檔案位於卸除式磁碟（通常是快閃記憶體）：無法保證覆寫有效。")
_add("This file is on a network drive: the server and its backups may keep copies that Shiva cannot reach.",
     "這個檔案位於網路磁碟：伺服器及其備份可能保留 Shiva 無法觸及的副本。")
_add("Shiva could not tell what kind of drive this is; do not rely on overwriting.",
     "Shiva 無法判斷這是哪一種磁碟；不要仰賴覆寫。")
_add("This file is in a cloud-synced folder (%1): copies and old versions may remain online and in the provider's recycle bin.",
     "這個檔案位於雲端同步資料夾（%1）：副本與舊版本可能留在線上及服務商的資源回收筒。")
_add("The file system keeps a journal, and Windows shadow copies may hold earlier versions.",
     "檔案系統會保留日誌，Windows 陰影複本也可能保存較早的版本。")
_add("The file system keeps a journal and may write copy-on-write, and Windows shadow copies may hold earlier versions.",
     "檔案系統會保留日誌並可能採用寫入時複製，Windows 陰影複本也可能保存較早的版本。")
_s("Overwrite is best-effort: wear levelling on flash storage (SSDs, USB sticks), file system journals, "
   "shadow copies and cloud sync may keep copies. Full-disk encryption is the stronger protection.",
   "覆寫只能盡力而為：快閃儲存（SSD、USB 隨身碟）的損耗平均、檔案系統日誌、陰影複本與雲端同步都可能保留副本。",
   "全磁碟加密的保護更強。")
_many({
    "NOT cleaned: %T1.": "未清理：%1。",
    "Metadata, file name, size and times of this file are unchanged.": "這個檔案的中繼資料、檔名、大小與時間都沒有改變。",
    "The original was kept: files that were not cleaned are never shredded here.": "已保留原始檔：沒有清理過的檔案在這裡絕不會被銷毀。",
    "The original was kept. Cleaning changed its content: %T1.": "已保留原始檔。清理改變了其內容：%1。",
    "Read this file without isolation": "不隔離，直接讀取這個檔案",
    "Clean without isolation": "不隔離，直接清理",
    "Tick \"Read this file without isolation\" first.": "先勾選「不隔離，直接讀取這個檔案」。",
    "Continue": "繼續",
    "Back": "返回",
    "Isolation": "隔離",
    "Starting the file reader...": "正在啟動讀檔程式...",
    "Nothing was changed. Tick the box to continue without isolation.": "沒有任何變更。要不隔離就繼續，先勾選方塊。",
    "Warning: Windows can't isolate the file reader. A harmful file could read or change your files and use the network.": "警告：Windows 無法隔離讀檔程式。惡意檔案可能會讀取或變更您的檔案，並使用網路。",
    "Shiva reads files in a separate program, the file reader. When it is isolated, Windows keeps it off the network, and on NTFS drives it can open only Shiva's program files and files that Windows opens to every app (for example most of Program Files and some of ProgramData). It can still see the screen, the names of recent files, and your user and computer name. Files on FAT or exFAT drives stay open to it.": "Shiva 用另一個程式（讀檔程式）讀取檔案。隔離後，Windows 不讓它使用網路；在 NTFS 磁碟上，它只能開啟 Shiva 的程式檔案，以及 Windows 開放給所有程式的檔案（例如大部分的 Program Files 和部分的 ProgramData）。它仍然看得到螢幕、最近使用的檔案名稱、您的使用者名稱和電腦名稱，也能開啟 FAT 或 exFAT 磁碟上的檔案。",
    "Isolation doesn't work when Shiva runs from source or its folder is on a FAT or exFAT drive, and may not work when you can't change that folder. If the folder is the cause, close Shiva and move its folder to a folder of your own on an NTFS drive.": "從原始碼執行 Shiva，或 Shiva 的資料夾在 FAT 或 exFAT 磁碟上時，無法隔離；您無法變更該資料夾時，也可能無法隔離。原因在資料夾時，先關閉 Shiva，再把資料夾移到 NTFS 磁碟上您自己的資料夾。",
    "Ticking the box covers this run or this file only. It is not saved.": "勾選只適用於這一次執行或這個檔案，不會儲存。",
    "Windows couldn't isolate the file reader, so this file was not cleaned.": "Windows 無法隔離讀檔程式，因此沒有清理這個檔案。",
    "The copy is not saved yet. Close again to discard it.": "副本尚未儲存。再關閉一次就會捨棄它。",
    "The content of this file is not the type shown in the list": "檔案內容與清單顯示的類型不符",
    "This file type cannot be cleaned yet": "目前還不能清理這種檔案類型",
    "Output folder is not writable": "輸出資料夾無法寫入",
    "The output folder does not exist: %1": "輸出資料夾不存在：%1",
    "Can't write to the output folder %1: %2": "無法寫入輸出資料夾 %1：%2",
})

# ------------------------------------------------------------------ cleaners: category labels, details, limits, warnings
for _k, _zh in {
    "info": "文件資訊", "xmp": "XMP 中繼資料", "embedded_files": "內嵌檔案", "javascript": "JavaScript 與動作",
    "xfa": "XFA 表單", "thumbnails": "縮圖", "pieceinfo": "PieceInfo（應用程式資料）",
    "annotation_authors": "註解的作者與日期", "form_values": "表單欄位的值", "bookmarks": "書籤（大綱）",
    "annotations": "註解與標記（備忘、螢光標示、印章、繪圖）", "links": "連結（可點選的區域）",
    "hidden_text": "隱藏文字（不可見的文字層）", "hidden_layers": "隱藏圖層（預設為關閉）",
    "navigation_data": "命名目的地與文章串", "doc_labels": "頁碼標籤、輸出意圖與網頁擷取資料",
    "structure_text": "無障礙文字與文件語言", "doc_id": "文件 ID", "flatten": "把頁面轉成圖片（可移除被遮蓋的文字）",
}.items():
    _add(pdf._LABELS[_k], _zh)

_many({
    "%N1 object(s) with /Metadata": "%1 個含 /Metadata 的物件",
    "%N1 in structure elements or threads": "%1 個位於結構元素或文章串中",
    "%N1 attachment source(s)": "%1 個附件來源",
    "%N1 script or action entry(ies)": "%1 個指令碼或動作項目",
    "XFA form data": "XFA 表單資料",
    "%N1 thumbnail(s)": "%1 張縮圖",
    "%N1 PieceInfo dictionary(ies)": "%1 個 PieceInfo 字典",
    "%N1 annotation(s) with author/date fields": "%1 個含作者/日期欄位的註解",
    "%N1 field(s) with values": "%1 個有值的欄位",
    "%N1 bookmark(s)": "%1 個書籤",
    "%N1 file attachment(s) are kept unless 'Embedded files' is selected": "%1 個檔案附件會保留，除非勾選「內嵌檔案」",
    "%N1 link(s)": "%1 個連結",
    "%N1 invisible text operator(s)": "%1 個不可見的文字運算子",
    "%N1 hidden layer(s): %2": "%1 個隱藏圖層：%2",
    "%N1 content span(s)": "%1 段內容",
    "%N1 layer(s) that are off on screen but print are kept": "%1 個螢幕上關閉但會列印的圖層會保留",
    "%N1 destination/thread source(s)": "%1 個目的地/文章串來源",
    "%N1 text entry(ies) (/Alt, /ActualText, /Lang)": "%1 個文字項目（/Alt、/ActualText、/Lang）",
    "%N1 text entry(ies) (/Alt, /ActualText, /Lang), %N2 inside page content": "%1 個文字項目（/Alt、/ActualText、/Lang），其中 %2 個在頁面內容裡",
    "trailer /ID": "檔案尾端的 /ID",
    "%N1 page(s) become images": "%1 頁會變成圖片",
    "possible covered content on %N1 page(s)": "%1 頁可能有被遮蓋的內容",
    "text becomes unselectable and unsearchable, links, bookmarks and forms are lost, the file is usually larger":
        "文字將無法選取與搜尋，連結、書籤與表單會消失，檔案通常會變大",
    "Warning: possible covered content on page %N1 (a filled rectangle is drawn over text).":
        "警告：第 %1 頁可能有被遮蓋的內容（文字上方畫了一個填色矩形）。",
    "Nothing was removed; covered text stays in the file.": "沒有移除任何東西；被遮蓋的文字仍留在檔案中。",
    "Warning: possible covered content on %N1 more page(s).": "警告：另有 %1 頁可能有被遮蓋的內容。",
    "form object without its own resources was left unchanged (page %N1)": "沒有自己資源的表單物件未被更動（第 %1 頁）",
    "form objects without their own resources were left unchanged (%N1 more pages)": "沒有自己資源的表單物件未被更動（另有 %1 頁）",
    "hidden layers were not removed: a form object without its own resources depends on them":
        "隱藏圖層沒有移除：有一個沒有自己資源的表單物件依賴它們",
    "Page %N1: content could not be parsed, so hidden text and layers on it were not removed.":
        "第 %1 頁：內容無法解析，所以該頁的隱藏文字與圖層未被移除。",
    "visible text may have moved (page %N1)": "可見文字可能移動了位置（第 %1 頁）",
    "visible text may have moved (%N1 more pages)": "可見文字可能移動了位置（另有 %1 頁）",
    "extra data after the PDF end (%%EOF)": "PDF 結尾之後的多餘資料（%%EOF）",
    "damaged PDF structure was repaired (some content may be lost)": "已修復損毀的 PDF 結構（部分內容可能遺失）",
    "Every page is now a single image; text, links, bookmarks and forms of the original are not in the copy.":
        "每一頁現在都是一張圖片；原始檔的文字、連結、書籤與表單不在這份副本裡。",
})
_add(pdf.IMAGES_WARNING, "PDF 內嵌的圖片不會被清理。")
_s(pdf.NOT_CLEANED_WARNING,
   "沒有清理，而且此處無法偵測：被其他可見物件壓在下面的隱藏內容（例如被黑色矩形或另一張圖片蓋住的文字或圖片：失敗的塗黑）、"
   "帶有自己中繼資料（Exif）的圖片、字型與字型子集，以及所有可見的文字。",
   "白色、極小或位於頁面之外的文字不會被當作隱藏文字。",
   "用可以選取文字的檢視器檢查結果。")
_s(pdf.ANNOT_TEXT_WARNING, "已保留註解與標記：它們的文字仍在檔案裡（要移除選「註解與標記」）。")
_s(pdf.FLATTEN_SUPERSEDES, "轉成圖片會用圖片取代每一頁並產生新檔案，所以其他勾選的項目也會一併移除。")
_s(pdf.LIMIT_HIDDEN_TEXT,
   "隱藏文字指以繪製模式 3（不可見）畫出的文字，例如 OCR 文字層，或位於已關閉圖層中的文字。",
   "白色、極小、被裁切或位於頁面之外的文字不會被偵測到。")
_s(pdf.LIMIT_COVERED,
   "被其他物件壓在下面的內容（例如被黑色矩形蓋住的文字：失敗的塗黑）不會被移除。",
   "只有簡單的情況才會出現警告，使用圖形狀態資源（gs）的頁面則完全不會警告。")
_s(pdf.LIMIT_IMAGES, "PDF 內的圖片保有自己的中繼資料（Exif），不會被清理。")
_s(pdf.LIMIT_ATTACHMENTS,
   "檔案附件只有勾選「內嵌檔案」才會移除，勾選「註解與標記」不會移除。",
   "移除「註解與標記」也會移除用填寫與簽署輸入的文字、文字方塊、印章與手繪簽名。")
_s(pdf.LIMIT_SIGNATURES, "已簽署的 PDF 會被拒絕，因為清理會使簽章失效。")
_s(pdf.LIMIT_LAYERS,
   "隱藏圖層只依預設的圖層設定判斷。",
   "螢幕上關閉但列印時開啟的圖層會保留。",
   "註解外觀、圖樣、Type 3 字型與柔邊遮色片內的圖層內容，以及沒有自己資源的共用表單物件內的圖層內容，都不會處理。")
_s(pdf.LIMIT_ACCESSIBILITY,
   "移除無障礙文字（替代文字、取代文字、語言）會改變螢幕閱讀器與搜尋能用到的內容；預設為關閉。")

# Office / ODF categories (label, detail) and always-kept rows
for _k, (_zl, _zd) in {
    "props": ("文件屬性", "作者、最後修改者、日期、標題、主旨、關鍵字"),
    "app": ("應用程式屬性", "公司、範本名稱、應用程式、統計資料"),
    "custom": ("自訂文件屬性", "使用者自訂的名稱/值欄位"),
    "thumbnail": ("縮圖", "第一頁的小型預覽圖"),
    "rsid": ("編輯工作階段識別碼", "把編輯內容連到工作階段的 rsid 編號"),
    "template": ("範本連結與檔案路徑", "範本與儲存檔案的路徑"),
    "printer": ("印表機設定", "印表機名稱與設定"),
    "people": ("作者清單", "編輯或加註者的姓名與帳號（保留註解時會自動保留）"),
    "customxml": ("自訂 XML 資料與標籤", "增益集與文件管理系統儲存的資料"),
    "label": ("敏感度標籤", "組織的分類標籤"),
    "cache": ("隱藏的快取與殘留檔案", "垃圾資料夾、版面快取、介面設定、內嵌物件的預覽圖"),
    "settings": ("檢視與網頁設定", "視窗、簡報與網頁發佈設定"),
    "comments": ("註解", "註解與回覆，含其作者"),
    "tracked": ("追蹤修訂（接受插入、移除刪除）", "誰改了什麼；文字會保留最新版本"),
    "glossary": ("詞彙庫（建置組塊）", "已儲存的建置組塊（自動圖文集、快速組件）"),
}.items():
    _lab, _det, _cc = office.CATEGORIES[_k]
    _add(_lab, _zl); _add(_det, _zd)
_add(office.C_PROPS, "文件屬性（作者、日期）")
_add(office.C_APP, "應用程式屬性（公司、範本、統計資料）")
_add(office.C_TRACK, "追蹤修訂")
_add(office.C_COMMENTS, "註解")
_add(office.C_RSID, "編輯工作階段識別碼（rsid）")
_add(office.C_TEMPLATE, "文件範本的連結（路徑）")
_add(office.C_PATH, "文件在本機的檔案路徑")
_add(office.C_PRINTER, "印表機設定")
_add(office.C_GLOSSARY, "詞彙庫（建置組塊）")
for _k, (_zl, _zd, _zr) in {
    "theme": ("佈景主題檔案", "文件設計的色彩、字型與效果", "一律保留：不含個人資料，移除可能改變文件外觀。"),
    "numbering": ("編號定義", "清單與標題的編號樣式", "一律保留：不含個人資料，移除可能破壞清單與編號。"),
}.items():
    _lab, _det, _why = office._ALWAYS_KEPT[_k]
    _add(_lab, _zl); _add(_det, _zd); _add(_why, _zr)
_add("Parts that cannot be cleaned", "無法清理的部分")
_s(office._BLOCKING_REASON,
   "Shiva 無法清理這些部分，所以整個檔案會被拒絕。",
   "要繼續，在「格式設定」中選擇「從副本排除該部分」或「原樣複製該部分」。")
for _k, (_lab, _det, _cc) in office.CATEGORIES.items():
    if _cc:
        _add(f"{_lab} kept ({_det})", f"{CATALOG[_lab]}已保留（{CATALOG[_det]}）")
_many({
    "hidden trash folder": "隱藏的垃圾資料夾", "custom XML data": "自訂 XML 資料", "web settings": "網頁設定",
    "custom document properties": "自訂文件屬性", "thumbnail": "縮圖", "author list (people)": "作者清單",
    "custom tags": "自訂標籤", "view settings": "檢視設定", "presentation settings": "簡報設定",
    "relationship lists of removed parts": "已移除部分的關聯清單", "sensitivity label": "敏感度標籤",
    "object preview images": "物件預覽圖", "layout cache": "版面快取", "interface configuration": "介面設定",
    "file times and attributes stored in the zip": "壓縮檔內記錄的檔案時間與屬性",
    "file times, permissions and comments stored in the zip": "壓縮檔內記錄的檔案時間、權限與註解",
    "empty folders": "空資料夾", "embedded image metadata": "內嵌圖片的中繼資料",
    "embedded audio metadata": "內嵌音訊的中繼資料",
    "omitted member with an unsupported format: %1": "已排除格式不支援的成員：%1",
    "%1 was kept unchanged and may leak metadata": "%1 被原封不動地保留，可能洩漏中繼資料",
    "omitted member with an unsupported format: embedded file": "已排除格式不支援的成員：內嵌檔案",
    "embedded file was kept unchanged and may leak metadata": "內嵌檔案被原封不動地保留，可能洩漏中繼資料",
    steps.KEPT_UNCLEAN: "維持原樣的部分（未完全清理）",
})
# image, audio and archive labels
_many({
    "other APPn": "其他 APPn 區段", "JFIF thumbnail": "JFIF 縮圖", "ICC profile": "ICC 色彩描述檔",
    "Exif GPS": "Exif GPS 位置", "Exif camera/date": "Exif 相機/日期資料", "XMP": "XMP", "Exif": "Exif",
    "IPTC/Photoshop": "IPTC/Photoshop 資料", "JPEG comment": "JPEG 註解", "Exif orientation": "Exif 旋轉方向",
    "data after EOI": "影像結尾（EOI）之後的多餘資料",
    "The Exif orientation tag (%N1) was removed; the image may display rotated.": "已移除 Exif 旋轉標記（%1）；影像顯示時可能會是旋轉的。",
    "PNG text chunks": "PNG 文字區塊", "Exif (eXIf)": "Exif (eXIf)", "timestamp (tIME)": "時間戳記 (tIME)",
    "physical size (pHYs)": "實體尺寸 (pHYs)", "colour profile (iCCP)": "色彩描述檔 (iCCP)",
    "other PNG chunks": "其他 PNG 區塊", "data after IEND": "IEND 之後的多餘資料",
    "orientation tag (applied to the image)": "旋轉方向標籤（已套用到影像）",
    "TIFF description, author, camera, software and date tags": "TIFF 說明、作者、相機、軟體與日期標籤", "print resolution": "列印解析度",
    "other TIFF tags": "其他 TIFF 標籤", "map georeferencing": "地圖座標定位資料", "TIFF preview pages": "TIFF 預覽頁",
    "colour profile (ICCP)": "色彩描述檔 (ICCP)", "other WebP chunks": "其他 WebP 區塊",
    "data after the RIFF end": "RIFF 結尾之後的多餘資料",
    "colour profile (ICC)": "色彩描述檔 (ICC)", "plain text extension": "純文字擴充區塊",
    "visible text (plain text extension) removed": "已移除可見文字（純文字擴充區塊）",
    "GIF comments": "GIF 註解", "other application extensions": "其他應用程式擴充區塊",
    "an unrecognised application extension was dropped": "已捨棄一個無法辨識的應用程式擴充區塊",
    "data after the GIF trailer": "GIF 結尾之後的多餘資料",
    "application blocks": "應用程式區塊", "Vorbis comments": "Vorbis 註解", "cue sheet": "提示表",
    "embedded cover picture": "內嵌封面圖片", "other FLAC blocks": "其他 FLAC 區塊",
    "Opus comments": "Opus 註解", "encoder vendor string": "編碼器廠商字串",
    "unknown data after the audio stream": "音訊串流之後的未知資料",
    "ID3v2 tag": "ID3v2 標籤", "ID3v1 tag": "ID3v1 標籤", "APEv2 tag": "APEv2 標籤", "Lyrics3 tag": "Lyrics3 標籤",
})

# ------------------------------------------------------------------ inline warnings (confirmations replaced, 2026-11-03)
_many({
    "Warning about the ticked items": "勾選項目的警告",
    "Warning: every page becomes a picture.": "警告：每一頁都會變成圖片。",
    "Text can't be selected or searched, and links, bookmarks, form fields and attachments are lost.":
        "文字將無法選取或搜尋，連結、書籤、表單欄位與附件都會消失。",
    "Warning: the cleaned copy will not contain %1.": "警告：清理後的副本不會包含 %1。",
    "Default: JPEG and WebP images are re-encoded (slight quality loss)": "預設：JPEG 與 WebP 圖片會重新編碼（畫質略降）",
    "Starts only after a trial decrypt passes.": "通過試解密驗證後才會銷毀。",
    "Best effort: traces can remain.": "盡力而為：痕跡可能殘留。",
    "Warning: parts that can't be cleaned are copied as they are and may still hold personal metadata.":
        "警告：無法清理的部分會原封不動地複製，可能仍含有個人的中繼資料。",
    "Warning: these files keep their metadata inside the encrypted copy, and their originals are not deleted.":
        "警告：這些檔案的中繼資料會留在加密後的副本裡，它們的原始檔也不會被刪除。",
})

# ------------------------------------------------------------------ shred caveat redesign (2026-11-03)
_many({
    # page line, links, dialog
    "Learn about shredding": "了解銷毀", "Learn why shredding can fail": "了解為什麼銷毀可能失敗",
    "Shredding is best effort: traces can remain.": "銷毀只能盡力而為：痕跡可能殘留。",
    "Shred %U after encrypting?": "加密後要銷毀 %U嗎？",
    "Shred %U after cleaning?": "清理後要銷毀 %U嗎？",
    "Shred originals": "銷毀原始檔",
    "They will be overwritten and deleted as far as the drive allows.": "它們會在磁碟允許的範圍內被覆寫並刪除。",
    "Shiva keeps no copy and you can't undo this.": "Shiva 不會保留副本，也無法復原。",
    "After each encrypted copy passes a trial decrypt, its original is overwritten and deleted as far as the drive allows.":
        "每個加密副本通過試解密後，其原始檔會在磁碟允許的範圍內被覆寫並刪除。",
    "If a check fails, the original is kept.": "如果檢查失敗，就會保留原始檔。",
    "Each original is overwritten and deleted as far as the drive allows, once its encrypted file passes a trial decrypt. A failed check keeps it. You can't undo this.":
        "每個原始檔會在磁碟允許的範圍內被覆寫並刪除，但只在其加密檔案通過試解密之後。檢查失敗就會保留。這無法復原。",
    "Add files...": "加入檔案...",
    "Available in a moment.": "稍後即可使用。", "Close": "關閉",
    # per-item warnings
    "Warning: on an SSD, so old data may stay on the drive.": "警告：位於 SSD，舊資料可能留在磁碟上。",
    "Warning: on a removable drive, so old data may stay on it.": "警告：位於卸除式磁碟，舊資料可能留在上面。",
    "Warning: on a network drive, so the server may keep copies.": "警告：位於網路磁碟，伺服器可能保留副本。",
    "Warning: in a cloud folder, so copies may stay online.": "警告：位於雲端資料夾，副本可能留在線上。",
    "Warning: on a drive of unknown type, so old data may stay on it.": "警告：位於類型不明的磁碟，舊資料可能留在上面。",
    "Warning: compressed by Windows, so old data may stay on the drive.": "警告：已被 Windows 壓縮，舊資料可能留在磁碟上。",
    "Warning: a sparse file, so old data may stay on the drive.": "警告：這是稀疏檔案，舊資料可能留在磁碟上。",
    "Warning: encrypted by Windows (EFS), so old data may stay on the drive.":
        "警告：已被 Windows 加密 (EFS)，舊資料可能留在磁碟上。",
    "Warning: contains a file compressed by Windows, so old data may stay on the drive.":
        "警告：內含已被 Windows 壓縮的檔案，舊資料可能留在磁碟上。",
    "Warning: contains a sparse file, so old data may stay on the drive.": "警告：內含稀疏檔案，舊資料可能留在磁碟上。",
    "Warning: contains a file encrypted by Windows (EFS), so old data may stay on the drive.":
        "警告：內含已被 Windows 加密 (EFS) 的檔案，舊資料可能留在磁碟上。",
    "This file is compressed by Windows: overwriting may leave the old data in other places on the drive.":
        "這個檔案已被 Windows 壓縮：覆寫後，舊資料可能留在磁碟的其他位置。",
    "This file is a sparse file: overwriting may leave the old data in other places on the drive.":
        "這個檔案是稀疏檔案：覆寫後，舊資料可能留在磁碟的其他位置。",
    "This file is encrypted by Windows (EFS): overwriting may leave the old data in other places on the drive.":
        "這個檔案已被 Windows 加密 (EFS)：覆寫後，舊資料可能留在磁碟的其他位置。",
    # About shredding
    "About shredding": "關於銷毀",
    "What Shred does": "銷毀做了什麼",
    "Shred overwrites the contents of an item, then deletes it.": "銷毀會覆寫項目的內容，然後刪除它。",
    "Shiva keeps no copy.": "Shiva 不會保留副本。",
    "Why it can fail": "為什麼可能失敗",
    "Overwriting writes to the file's own place on the drive.": "覆寫只會寫入檔案在磁碟上原本的位置。",
    "Some storage keeps older data elsewhere.": "有些儲存裝置會把較舊的資料保留在別的地方。",
    "SSDs and USB sticks: wear levelling (spreading writes over the chip) can leave old data in place.":
        "SSD 與隨身碟：損耗平均（把寫入分散到整個晶片）可能讓舊資料留在原處。",
    "File system journal: Windows can keep a log of recent changes, and very small files can live in the file index.":
        "檔案系統日誌：Windows 可能保留最近變更的紀錄，很小的檔案也可能存放在檔案索引裡。",
    "Shadow copies and backups: restore points or backups can hold earlier versions of a file.":
        "陰影複本與備份：還原點或備份可能保存檔案較早的版本。",
    "Cloud folders and network drives: the provider or server can keep copies and old versions.":
        "雲端資料夾與網路磁碟：服務商或伺服器可能保留副本與舊版本。",
    "What helps": "有什麼幫助",
    "Turn on full-disk encryption before you store sensitive files.": "存放敏感檔案之前，先開啟全磁碟加密。",
    "Recovered data is then unreadable without the disk's key.": "這樣即使資料被還原，沒有磁碟的金鑰也無法讀取。",
    "Keep sensitive files in encrypted form (use the Encrypt page) instead of leaving readable copies.":
        "敏感檔案以加密形式保存（使用「加密」頁面），不要留下可讀的副本。",
    "Before you give away or sell a drive, erase the whole drive with the maker's tool, or destroy it physically.": "送人或賣掉磁碟之前，用製造商的工具清除整顆磁碟，或將它實體破壞。",
    "What Shiva checks": "Shiva 會檢查什麼",
    "Shiva checks the drive type and cloud folders and shows a Warning on items that are worse than usual.":
        "Shiva 會檢查磁碟類型與雲端資料夾，並對風險比平常高的項目顯示警告。",
    "It can't see shadow copies or backups.": "它看不到陰影複本或備份。",
    "What Shiva can't promise": "Shiva 無法保證什麼",
    "Shiva can't promise that deleted data stays unrecoverable.": "Shiva 無法保證已刪除的資料不可復原。",
    'Results are labelled "best effort".': "結果會標示為「盡力而為」。",
})

# ------------------------------------------------------------------ recipient keys and key files
_many({
    "Encrypt with": "加密方式", "Decrypt with": "解密方式", "Password": "密碼", "Recipient keys": "收件人金鑰",
    "Key file": "私鑰檔",
    "Each recipient opens the files with their own key file.": "每位收件人用自己的私鑰檔開啟檔案。",
    "You type the same password to open the files.": "開啟檔案時輸入相同的密碼。",
    "You type the password the files were encrypted with.": "輸入加密這些檔案時使用的密碼。",
    "Choose the key file that matches the key the files were encrypted for.": "選擇與加密這些檔案時所用金鑰相符的私鑰檔。",
    "Public keys of the recipients": "收件人的公開金鑰",
    "Paste a public key here (starts with age1 or ssh-)": "在這裡貼上公開金鑰（以 age1 或 ssh- 開頭）",
    "SSH key. Press Add key to use it.": "SSH 金鑰。按「加入金鑰」使用它。",
    "Standard (SSH)": "標準 (SSH)",
    "Error: This SSH key type isn't supported. Use ssh-ed25519, ssh-rsa or an age key (starts with age1).":
        "錯誤：不支援這種 SSH 金鑰類型。使用 ssh-ed25519、ssh-rsa 或 age 金鑰（以 age1 開頭）。",
    "Error: This RSA key is shorter than 2048 bits. Use a longer RSA key or an ed25519 key.": "錯誤：這把 RSA 金鑰短於 2048 位元。使用較長的 RSA 金鑰或 ed25519 金鑰。",
    "Warning: a file encrypted to an SSH key carries a short tag of that key. Anyone with the file and the SSH public key "
    "(for example from GitHub) can tell the file was made for that key, and can match files made for the same key. "
    "age1 keys add no such tag.":
        "警告：加密給 SSH 金鑰的檔案，會帶有該金鑰的簡短標籤。任何人只要有該檔案和這把 SSH 公開金鑰（例如從 GitHub 取得），"
        "就能判斷檔案是給這把金鑰的，也能找出給同一把金鑰的其他檔案。age1 金鑰沒有這種標籤。",
    "Warning: files encrypted only to an SSH key can't be opened once its private key is replaced or deleted. Add your "
    "own age key too, or keep the private key.":
        "警告：只加密給 SSH 金鑰的檔案，在其私鑰被更換或刪除後就無法開啟。同時加入您自己的 age 金鑰，或保留該私鑰。",
    "Public key check": "公開金鑰檢查",
    "Add key": "加入金鑰", "Add from file...": "從檔案加入...", "Remove selected key": "移除所選金鑰",
    "Recipient keys: type, key, source": "收件人金鑰：類型、金鑰、來源",
    "Key": "金鑰", "Source": "來源", "No keys added yet.": "尚未加入任何金鑰。",
    "Post-quantum": "後量子", "Standard": "標準", "Pasted": "貼上", "Your key file": "您的私鑰檔",
    "Your key file (optional)": "您的私鑰檔（選填）",
    "Used to verify the encrypted copy (required for shredding) and to encrypt to your own key.":
        "用來驗證加密後的複本（銷毀時必須有），以及加密給您自己的金鑰。",
    "Key file path": "私鑰檔路徑", "Choose key file...": "選擇私鑰檔...", "Choose key file": "選擇私鑰檔",
    "Key file password": "私鑰檔密碼", "Show password": "顯示密碼", "Hide password": "隱藏密碼",
    "Unlock": "解鎖", "Unlock the key file": "解鎖私鑰檔", "Key file status": "私鑰檔狀態",
    "Copy public key": "複製公開金鑰", "Public key copied.": "已複製公開金鑰。",
    "Post-quantum key.": "後量子金鑰。", "Standard key.": "標準金鑰。", "Unlocked.": "已解鎖。", "Ready.": "已就緒。",
    "Also encrypt to my own key": "同時加密給我自己的金鑰",
    "Paste a public key, or add keys from a file.": "貼上公開金鑰，或從檔案加入金鑰。",
    "Post-quantum key. Press Add key to use it.": "後量子金鑰。按「加入金鑰」使用它。",
    "Standard key. Press Add key to use it.": "標準金鑰。按「加入金鑰」使用它。",
    "%1 keys found (%2 post-quantum, %3 standard). Press Add key to use them.":
        "找到 %1 把金鑰（%2 把後量子、%3 把標準）。按「加入金鑰」使用它們。",
    "This key is already in the list.": "這把金鑰已在清單中。",
    "Added 1 key.": "已加入 1 把金鑰。", "Added %1 keys.": "已加入 %1 把金鑰。",
    "Line %1 isn't a key and was skipped.": "第 %1 行不是金鑰，已略過。",
    "Added 1 key from %1.": "已從 %1 加入 1 把金鑰。",
    "Added %1 keys from %2.": "已從 %2 加入 %1 把金鑰。", "%1 already in the list.": "有 %1 把已在清單中。",
    "Removed 1 key.": "已移除 1 把金鑰。", "Removed %1 keys.": "已移除 %1 把金鑰。",
    "Untick \"Also encrypt to my own key\" to remove it.": "取消勾選「同時加密給我自己的金鑰」才能移除它。",
    "Options that need your key file were turned off. Choose or unlock it again.":
        "需要您私鑰檔的選項已關閉。重新選擇或解鎖私鑰檔。",
    "This key file needs its password.": "這個私鑰檔需要密碼。", "Enter it, then press Unlock.": "輸入後按「解鎖」。",
    "Error: No keys found in this file. Keys start with age1 or ssh-, one per line.":
        "錯誤：這個檔案中找不到金鑰。金鑰以 age1 或 ssh- 開頭，每行一把。",
    "Error: This isn't a key Shiva can use. Public keys start with age1 or ssh-.": "錯誤：這不是 Shiva 能使用的金鑰。公開金鑰以 age1 或 ssh- 開頭。",
    "Error: That is a secret key, not a public key. Shiva cleared the box. Never share it. It may still be in your "
    "clipboard history (Win+V): clear it there.":
        "錯誤：那是私密金鑰，不是公開金鑰。Shiva 已清空輸入框。切勿分享它。它可能仍留在剪貼簿歷程（Win+V）中，到那裡清除。",
    "Error: This file holds a secret key, not public keys. Use \"Choose key file...\" for it.":
        "錯誤：這個檔案是私密金鑰，不是公開金鑰。改用「選擇私鑰檔...」。",
    "Error: This file can't be read as a list of keys.": "錯誤：無法將這個檔案當作金鑰清單讀取。",
    "Error: A file can't use both post-quantum and standard keys. Remove one kind.":
        "錯誤：同一個檔案不能同時使用後量子與標準金鑰。移除其中一種。",
    "Error: The key file password is wrong, or the file is damaged. Enter it again.":
        "錯誤：私鑰檔密碼不正確，或檔案已損毀。重新輸入密碼。",
    "Error: This isn't a key file (no AGE-SECRET-KEY- line). Choose another one.":
        "錯誤：這不是私鑰檔（沒有 AGE-SECRET-KEY- 開頭的行）。選擇另一個。",
    "Error: Shiva can't decrypt with SSH keys. Choose an age key file, or use age in a terminal.":
        "錯誤：Shiva 無法用 SSH 金鑰解密。選擇 age 私鑰檔，或在終端機使用 age。",
    "Error: Keys for plugins or hardware devices aren't supported yet. Use an age key (starts with age1).":
        "錯誤：尚不支援外掛或硬體裝置的金鑰。使用 age 金鑰（以 age1 開頭）。",
    "Choose your key file": "選擇您的私鑰檔", "Key files (*.agekey *.txt);;All files (*)": "私鑰檔 (*.agekey *.txt);;所有檔案 (*)",
    "Add public keys from a file": "從檔案加入公開金鑰", "Text files (*.txt);;All files (*)": "文字檔 (*.txt);;所有檔案 (*)",
    # reasons and results (key_model)
    "Press Add key to use the pasted key.": "按「加入金鑰」使用貼上的金鑰。",
    "Add at least one recipient key.": "至少加入一把收件人金鑰。",
    "A file can't use both post-quantum and standard keys. Remove one kind.": "同一個檔案不能同時使用後量子與標準金鑰。移除其中一種。",
    "Choose a key file.": "選擇私鑰檔。", "This isn't a key file. Choose another one.": "這不是私鑰檔。選擇另一個。",
    "Shiva can't decrypt with SSH keys. Choose an age key file.": "Shiva 無法用 SSH 金鑰解密。選擇 age 私鑰檔。",
    "Enter the key file password, then press Unlock.": "輸入私鑰檔密碼，再按「解鎖」。",
    "Enter the key file password again.": "再輸入一次私鑰檔密碼。",
    "Shredding needs it to verify each encrypted copy.": "銷毀需要用它驗證每個加密後的副本。",
    "Choose your key file first.": "先選擇您的私鑰檔。", "Unlock your key file first.": "先解鎖您的私鑰檔。",
    "The trial decrypt uses your key file.": "試解密會使用您的私鑰檔。",
    "Post-quantum: yes (confirmed by age-inspect).": "後量子：是（age-inspect 已確認）。",
    "Post-quantum: no (age-inspect says the file does not use a post-quantum key).":
        "後量子：否（age-inspect 表示這個檔案未使用後量子金鑰）。",
    "Post-quantum: not confirmed (age-inspect gave no answer).": "後量子：未確認（age-inspect 沒有回答）。",
    "Encrypted for 1 key.": "已加密給 1 把金鑰。", "Encrypted for %N1 keys.": "已加密給 %1 把金鑰。",
    "Encrypted for 1 key (post-quantum).": "已加密給 1 把金鑰（後量子）。",
    "Encrypted for %N1 keys (post-quantum).": "已加密給 %1 把金鑰（後量子）。",
    "Not confirmed as post-quantum: see details.": "未確認為後量子：請見詳細資料。",
    "Verified with your key file.": "已用您的私鑰檔驗證。", "Not verified (no key file).": "未驗證（沒有私鑰檔）。",
    "Decrypted with your key file to %T1.": "已解密並存為 %1（使用您的私鑰檔）。",
    "1 post-quantum key.": "1 把後量子金鑰。", "%N1 post-quantum keys.": "%1 把後量子金鑰。",
    "1 standard key.": "1 把標準金鑰。", "%N1 standard keys.": "%1 把標準金鑰。",
    "A key file is needed to open this file. Choose one and run again.": "開啟這個檔案需要私鑰檔。選擇一個，再執行。",
    "Shredding needs your key file to verify the encrypted copy first. Choose it, or turn off shredding.":
        "銷毀需要您的私鑰檔，才能先驗證加密後的副本。選擇私鑰檔，或關閉銷毀。",
    "Enter the key file password and run again.": "輸入私鑰檔密碼，再執行。",
    "The key file password is wrong, or the key file is damaged. Check the password and run again.":
        "私鑰檔密碼不正確，或私鑰檔已損毀。檢查密碼後再執行。",
    "The key file is damaged. Use a backup copy of it.": "私鑰檔已損毀。改用它的備份。",
    "A key in the list was rejected. Remove it and run again.": "清單中有一把金鑰被拒絕。移除它，再執行。",
    "Too many keys for one file. Remove some and run again.": "同一個檔案的金鑰太多。移除一些，再執行。",
    "Too many keys for one file. Remove some.": "同一個檔案的金鑰太多。移除一些。",
    "Error: Too many keys for one file. Remove some.": "錯誤：同一個檔案的金鑰太多。移除一些。",
    "This key file can't open this file. It may be for another key, use a password, or be damaged. Try another key file, or choose Password.":
        "這個私鑰檔無法開啟這個檔案。檔案可能是給另一把金鑰、使用密碼，或已損毀。試試其他私鑰檔，或選擇「密碼」。",
    "Your key file isn't one of the recipients. Tick \"Also encrypt to my own key\", or remove the key file.":
        "您的私鑰檔不在收件人之中。勾選「同時加密給我自己的金鑰」，或移除私鑰檔。",
})

_many({
    "Remove key file": "移除私鑰檔",
    "%1, %2 characters, %3": "%1，%2 個字元，%3",
    "%1 key, %2 characters, starts %3, ends %4, from %5": "%1金鑰，%2 個字元，開頭 %3，結尾 %4，來源 %5",
    "Error: Shiva could not read the key file. Nothing was changed.": "錯誤：Shiva 無法讀取這個私鑰檔。沒有變更任何東西。",
})

# ------------------------------------------------------------------ Create a key pair
_many({
    "Create a key pair": "建立金鑰組", "Create key pair": "建立金鑰組",
    "Create key pair...": "建立金鑰組...", "No key file yet?": "還沒有私鑰檔？",
    "Use as my key file": "設為我的私鑰檔", "Use this key file": "使用這個私鑰檔",
    "A key pair has a public key that you share and a key file that you keep. People encrypt files with your public key. Only your key file opens them.":
        "金鑰組包含您要分享的公開金鑰，以及您要保管的私鑰檔。別人用您的公開金鑰加密檔案，只有您的私鑰檔能開啟。",
    "Key type": "金鑰類型", "Post-quantum (recommended)": "後量子（建議）",
    "Designed to resist attacks by future quantum computers. The public key is very long (about 2,000 characters). Anyone opening the files needs age 1.3.0 or later.":
        "設計用來抵抗未來量子電腦的攻擊。公開金鑰很長（約 2,000 個字元）。開啟檔案的人需要 age 1.3.0 或更新版本。",
    "A short public key. Works with every version of age.": "公開金鑰很短。適用於所有版本的 age。",
    "Warning: files encrypted with a standard key could be opened by a future quantum computer.":
        "警告：用標準金鑰加密的檔案，未來可能被量子電腦開啟。",
    "Save the key file as": "私鑰檔儲存為", "Choose...": "選擇...", "Choose where to save the key file": "選擇私鑰檔的儲存位置",
    "Save the key file": "儲存私鑰檔",
    "Protect the key file with a password": "用密碼保護私鑰檔", "Repeat password": "再次輸入密碼",
    "Password check": "密碼檢查",
    "Passwords match": "兩次密碼相符", "Passwords do not match": "兩次密碼不相符",
    "Creating...": "建立中...",
    "Key pair created": "已建立金鑰組", "Key file: %1": "私鑰檔：%1",
    "Post-quantum key file, protected with a password.": "後量子私鑰檔，以密碼保護。",
    "Post-quantum key file, not protected.": "後量子私鑰檔，沒有密碼保護。",
    "Standard key file, protected with a password.": "標準私鑰檔，以密碼保護。",
    "Standard key file, not protected.": "標準私鑰檔，沒有密碼保護。",
    "yes": "是", "no": "否",
    "Public key": "公開金鑰", "Public key (safe to share)": "公開金鑰（可安全分享）",
    "Save public key...": "儲存公開金鑰...", "Save the public key": "儲存公開金鑰",
    "Save a backup copy...": "儲存備份...", "Save a backup copy of the key file": "儲存私鑰檔的備份",
    "Warning: make a backup copy of the key file now. If it is lost, files encrypted to this key can't be opened.":
        "警告：現在就備份私鑰檔。遺失後，加密給這把金鑰的檔案將無法開啟。",
    "Warning: this key file is not protected. Keep it in a private place.": "警告：這個私鑰檔沒有密碼保護。存放在只有您能讀取的地方。",
    "Warning: this folder is cloud-synced (%1). A copy of the key file will be uploaded.":
        "警告：這個資料夾由雲端同步（%1）。私鑰檔的副本會被上傳。",
    "Warning: this folder is on a network drive. The server may keep copies.": "警告：這個資料夾位於網路磁碟。伺服器可能保留副本。",
    "Error: A file with this name already exists. Nothing was created.": "錯誤：已有同名檔案。沒有建立任何東西。",
    "Error: The key file could not be saved. Nothing was created. (The folder may be read-only or full.)":
        "錯誤：無法儲存私鑰檔。沒有建立任何東西。（資料夾可能唯讀或已滿。）",
    "Error: The public key could not be saved.": "錯誤：無法儲存公開金鑰。",
    "Error: The backup copy could not be saved.": "錯誤：無法儲存備份。",
    # key_model
    "Choose where to save the key file.": "選擇私鑰檔的儲存位置。",
    "Enter a password, or untick the password box.": "輸入密碼，或取消勾選密碼保護。",
    "Passwords do not match.": "兩次密碼不相符。",
    "A file with this name already exists. Choose another name.": "已有同名檔案。選擇其他名稱。",
    "Warning: if you lose this key file, or forget its password, files encrypted only to this key can't be opened. No one can recover them. Keep a backup copy somewhere safe, away from this computer.":
        "警告：若遺失這個私鑰檔或忘記它的密碼，只加密給這把金鑰的檔案將無法開啟，沒有人能救回。把備份存放在安全、遠離這台電腦的地方。",
    "Warning: without a password, anyone who can read this file can open your files. Shiva can't limit who can read it.":
        "警告：沒有密碼時，任何能讀取這個檔案的人都能開啟您的檔案。Shiva 無法限制誰能讀取它。",
    "Warning: short password. Use 8 or more characters.": "警告：密碼太短。使用 8 個字元以上。",
})

_many({
    "Use Choose..., or type a full path starting with a drive letter.": "按「選擇...」，或輸入以磁碟代號開頭的完整路徑。",
    "The file name can't contain a colon.": "檔名不能包含冒號。", "That folder doesn't exist.": "這個資料夾不存在。",
    "Error: That folder doesn't exist. Nothing was created.": "錯誤：這個資料夾不存在。沒有建立任何東西。",
    "Error: Shiva could not create the key. Nothing was created.": "錯誤：Shiva 無法建立金鑰。沒有建立任何東西。",
    "Public key saved: %1": "已儲存公開金鑰：%1", "Backup saved: %1": "已儲存備份：%1",
})


# ------------------------------------------------------------------ password generator
_many({
    "&Generate...": "產生(&G)...", "Generate a password": "產生密碼", "Generate a password (Alt+G)": "產生密碼 (Alt+G)",
    "Password randomness": "密碼的隨機程度", "Randomness: about %1 bits.": "隨機程度：約 %1 位元。",
    "Copy": "複製", "Cut": "剪下", "Paste": "貼上", "Select all": "全選", "Made from": "組成方式", "Random words": "隨機單字", "Random characters": "隨機字元",
    "Generated password": "產生的密碼", "Generate &new": "重新產生(&N)", "&Copy": "複製(&C)", "&Use this password": "使用這組密碼(&U)",
    "Number of words": "單字數", "Separator": "分隔符號", "Words": "單字數", "Capitalize each word": "單字首字母大寫",
    "Add a digit after each word": "每個單字後加一位數字", "Password length in characters": "密碼長度（字元數）",
    "Capital letters": "大寫字母", "Digits (0-9)": "數字 (0-9)", "Symbols (!@#$%^&*)": "符號 (!@#$%^&*)", "Hyphen (-)": "連字號 (-)",
    "Space": "空格", "Period (.)": "句點 (.)", "Length": "長度", "characters": "個字元",
    "Look-alike letters (i, l, o, I, L, O) are left out.": "容易看錯的字母（i、l、o、I、L、O）不會出現。",
    "The password is made on this computer.": "密碼在這台電腦上產生。",
    "Password generator": "密碼產生器", "Type a generated password again instead of pasting it": "重新輸入產生的密碼，不用貼上",
    "Applies only to a password made with Generate.": "只適用於用「產生」做出的密碼。",
    "Wait for the run to finish.": "等這次執行結束。",
    "Anyone who guesses the password can open the file.": "猜中密碼的人就能開啟檔案。",
    "This replaces the password you typed.": "這會取代您輸入的密碼。",
    "The clipboard still holds it for about %1 seconds.": "剪貼簿還會保留約 %1 秒。",
})
_s("Opens a window that makes a random password. Nothing changes until you choose Use this password.",
   "開啟一個產生隨機密碼的視窗。", "在您選擇「使用這組密碼」之前，不會有任何變更。")
_s("Copies the password to the clipboard. Other programs can read it while it is there.",
   "把密碼複製到剪貼簿。", "在剪貼簿中，其他程式能讀取它。")
_s("Each extra bit doubles the guesses needed. Assumes the attacker knows how Shiva makes passwords.",
   "每多 1 位元，需要猜的次數就加倍。", "此數字假設攻擊者知道 Shiva 的產生方式。")
_s("Password filled in and shown. Type it again under Repeat password.", "已填入並顯示密碼。", "在「再次輸入密碼」欄輸入同一組密碼。")
_s("Type the password. Pasting is off.", "輸入密碼。", "無法貼上。")
_s("Can't paste here. Type the password.", "這裡無法貼上。", "輸入密碼。")
_s("New password. About %1 bits of randomness.", "新的密碼。", "隨機程度約 %1 位元。")
_s("Copied. Shiva clears it from the clipboard in %1 seconds.", "已複製。", "Shiva 會在 %1 秒後從剪貼簿清除。")
_s("Warning: Shiva can't recover this password. Without it, files encrypted with it can't be opened.",
   "警告：Shiva 無法找回這個密碼。", "沒有它，就打不開用它加密的檔案。")
_s("Warning: Copying lets other programs read the password. Windows may also keep it in clipboard history (Win+V) or sync it to "
   "other devices. Shiva asks Windows not to, and removes the password from the clipboard after %1 seconds if it is still there.",
   "警告：複製後，其他程式能讀取這個密碼。", "Windows 也可能把它保留在剪貼簿歷程記錄 (Win+V)，或同步到其他裝置。",
   "Shiva 會要求 Windows 不要這樣做；若密碼仍在剪貼簿中，會在 %1 秒後清除。")
_s("The word list is missing or damaged. Use random characters.", "單字表遺失或已損毀。", "改用隨機字元。")
_s("Error: The word list is missing or damaged. Use random characters.", "錯誤：單字表遺失或已損毀。", "改用隨機字元。")
_s("The words are English (EFF large word list). To type them, switch to an English keyboard.",
   "單字為英文（來自 EFF 大型單字表）。", "輸入時，切換為英文輸入法。")
_s("Error: Couldn't make a password. Try again.", "錯誤：無法產生密碼。", "再試一次。")
_s("Warning: Under %1 bits. Add more words.", "警告：低於 %1 位元。", "增加單字數。")
_s("Warning: Under %1 bits. Add more characters.", "警告：低於 %1 位元。", "增加字元數。")

_many({
    "The cleaning helper returned far more data than expected and was stopped; the file was not changed":
        "清理程序回傳的資料遠多於預期，已被停止；檔案沒有變更",
    "The cleaning helper sent an answer that could not be read; the file was not changed": "清理程序傳回的答覆無法讀取；檔案沒有變更",
})

# ------------------------------------------------------------------ WAV, SVG and EPUB cleaning labels
_many({
    "BWF broadcast extension (bext)": "BWF 廣播擴充區塊 (bext)", "ID3 tag": "ID3 標籤",
    "broadcast automation data (cart)": "廣播自動化資料 (cart)", "display name (DISP)": "顯示名稱 (DISP)", "padding chunks": "填充區塊", "unknown chunks": "未知區塊",
    "LIST/INFO tags": "LIST/INFO 標籤", "LIST labels and notes (adtl)": "LIST 標籤與註記 (adtl)",
    "cue points": "提示點", "sampler loop data (smpl)": "取樣器循環資料 (smpl)",
    "instrument data (inst)": "樂器資料 (inst)", "ACID loop data": "ACID 循環資料",
    "Inkscape data": "Inkscape 資料", "Adobe data": "Adobe 資料", "Sketch data": "Sketch 資料",
    "Figma data": "Figma 資料", "Affinity data": "Affinity 資料", "RDF metadata": "RDF 中繼資料",
    "Dublin Core metadata": "Dublin Core 中繼資料", "licence metadata": "授權中繼資料",
    "data from other XML extensions": "其他 XML 擴充的資料", "custom data-* attributes": "自訂 data-* 屬性",
    "metadata element": "中繼資料元素", "generator note": "產生器註記",
    "title and description text": "標題與描述文字",
    "DOCTYPE declaration": "DOCTYPE 宣告",
    "XML comments": "XML 註解", "CSS comments": "CSS 註解", "processing instructions": "處理指令",
    "embedded file": "內嵌檔案", "embedded file: %T1": "內嵌檔案：%T1", "%1: embedded file: %T2": "%1：內嵌檔案：%T2",
    "author and publisher fields": "作者與出版者欄位", "publication dates": "出版日期",
    "rights and descriptive fields": "權利與描述欄位",
    "application and descriptive tags (calibre and others)": "應用程式與描述標籤（calibre 等）",
    "extra identifiers (ISBN and others)": "額外識別碼（ISBN 等）", "last-modified date (set to a fixed date)": "最後修改日期（已設為固定值）",
    "comments and processing instructions in book files": "書籍檔案中的註解與處理指令",
    "generator and descriptive tags in book pages": "書頁中的產生器與描述標籤",
    "author and generator in the table of contents": "目錄中的作者與產生器",
    "links to other metadata files": "指向其他中繼資料檔案的連結", "operating-system leftovers": "作業系統遺留檔案",
    "reading positions and bookmarks": "閱讀位置與書籤", "iTunes metadata": "iTunes 中繼資料",
    "book container metadata": "書籍容器中繼資料", "title (required by EPUB)": "標題（EPUB 必備）",
    "book identifier (replaced)": "書籍識別碼（已替換）",
    "embedded fonts (copied unchanged)": "內嵌字型（原樣複製）",
})

# ------------------------------------------------------------------ the Check page
_many({
    "Hidden text is not checked here. Open the Check page": "這裡不檢查隱藏文字。前往「檢查」頁",
    "Check": "檢查", "Choose PDF...": "選擇 PDF...", "Choose PDF": "選擇 PDF", "PDF files": "PDF 檔案", "All files": "所有檔案",
    "Drop one PDF to check it": "把一個 PDF 拖到這裡檢查", "Looks for text that programs read and you don't see.": "尋找程式讀得到、您卻看不到的文字。",
    "Making the copy and checking it...": "正在製作副本並檢查...", "Saving...": "儲存中...", "%1 %N2 s": "%1 %2 秒", "Progress": "進度",
    "Make copy": "製作副本", "Save copy": "儲存副本", "Back to findings": "回到檢查結果", "Try again": "再試一次", "Choose folder": "選擇資料夾",
    "Full text": "全文", "Full text...": "全文...", "Previous finding": "上一項結果", "Next finding": "下一項結果", "Previous page": "上一頁", "Next page": "下一頁",
    "Findings by page": "各頁的檢查結果", "Text of the selected finding": "所選結果的文字", "Before you save the copy": "儲存副本之前", "Nothing to list.": "沒有可列出的項目。",
    "No place to mark on the page.": "頁面上沒有可標示的位置。", "Programs read:": "程式讀到的：", "The page shows:": "頁面顯示的：",
    "Also remove faint text (%1)": "一併移除淡色文字（%1）", "In a copy, scanned pages lose their searchable text.": "副本中的掃描頁會失去可搜尋的文字。",
    "Page %N1, %2, %N3 of %N4": "第 %1 頁，%2，第 %3 項，共 %4 項", "%N1 of %N2": "%1／%2", "Page %N1 of %N2": "第 %1 頁，共 %2 頁",
    "Picture of page %1 of %2": "第 %1 頁的圖片，共 %2 頁", "Outlined: finding %1 of %2.": "已框出：第 %1 項，共 %2 項。",
    "Loading page %1...": "正在載入第 %1 頁...", "Page %1 couldn't be drawn.": "無法畫出第 %1 頁。",
    "Check one PDF at a time.": "一次檢查一個 PDF。", "Save the copy or go back to the findings first.": "先儲存副本，或回到檢查結果。",
    "Language not changed: the copy on the Check page is not saved yet.": "語言未變更：「檢查」頁的副本還沒儲存。", "Choose a PDF first.": "先選擇 PDF。",
    "No copy to make: these checks found no hidden text.": "這些檢查沒有找到隱藏文字，所以沒有副本可製作。", "Previous results cleared.": "已清除先前的結果。",
    "Choose Check, Clean metadata, Encrypt or Shred.": "選擇「檢查」、「清理中繼資料」、「加密」或「銷毀」。",
    "The copy named in the details was written but could not be read back, so it was not checked. Delete it and run again.":
        "詳細資料列出的副本已寫入，但無法讀回，所以沒有核對。請刪除它，再執行一次。",
    "%1 was written but could not be read back, so it was not checked. Delete it and save again.":
        "%1 已寫入，但無法讀回，所以沒有核對。請刪除它，再儲存一次。",
    "Not saved yet.": "尚未儲存。", "Saved %1.": "已儲存 %1。", "Saves as %1": "儲存為 %1", "The copy couldn't be saved. Choose another folder.": "無法儲存副本。改選其他資料夾。",
    "An unfinished file may be left: %1": "可能留下未完成的檔案：%1", "The name was taken, so a number was added.": "這個名稱已有檔案，所以加上了編號。",
    "The \"from the internet\" mark can't be kept on this drive.": "這個磁碟機無法保留「來自網際網路」的標記。",
    "This PDF is larger than 256 MB, so it can't be checked.": "這個 PDF 超過 256 MB，無法檢查。", "This file can't be read.": "無法讀取這個檔案。",
    "This file can't be opened as a PDF.": "無法把這個檔案當作 PDF 開啟。", "Tick \"Also remove faint text\" first.": "先勾選「一併移除淡色文字」。",
    "No copy was made: the folder of this file can't be written. Copy the PDF to another folder and check it there.": "沒有製作副本：這個檔案所在的資料夾無法寫入。把這個 PDF 複製到其他資料夾，再到那裡檢查。",
    # verdicts
    "This PDF couldn't be checked.": "無法檢查這個 PDF。", "This PDF needs a password to open, so it can't be checked.": "這個 PDF 需要密碼才能開啟，無法檢查。",
    "The check took too long and was stopped.": "檢查花費太久，已停止。",
    "No hidden text found in these checks.": "這些檢查沒有找到隱藏文字。",
    "Checked in part. No hidden text found in the parts that were checked.": "只檢查了一部分。已檢查的部分沒有找到隱藏文字。",
    "Hidden text found. Places: %1. Pages affected: %2.": "找到隱藏文字。共 %1 處，分布於 %2 頁。",
    "Programs read the searchable text on scanned pages. It was not compared with the picture. Pages affected: %1.":
        "程式讀得到掃描頁的可搜尋文字。這些文字未與圖片比對。共 %1 頁。",
    "Faint text found. Places: %1. Pages affected: %2. It is easy to miss.": "找到淡色文字，容易漏看。共 %1 處，分布於 %2 頁。",
    "Part of this file was not checked.": "這個檔案有一部分沒有檢查。",
    "Redaction marks were never applied. Text under them may still be there. Pages affected: %1.": "塗黑標記從未套用，底下的文字可能還在。共 %1 頁。",
    "Checked again: no hidden text found in these checks.": "已再次檢查：這些檢查沒有找到隱藏文字。",
    "Checked again. Faint text is still in the copy.": "已再次檢查。副本中仍有淡色文字。",
    "Checked again in part. See the list.": "已再次檢查，但只檢查了一部分。請見清單。",
    "Removed text still appears elsewhere in the copy.": "移除的文字仍出現在副本的其他地方。",
    # why there is no copy
    "This file restricts editing, so it is checked only. No copy is made.": "這個檔案限制編輯，所以只檢查，不製作副本。",
    "This PDF is signed. A copy would break the signature, so none is made.": "這個 PDF 有簽章。副本會破壞簽章，所以不製作。",
    "This kind of PDF form can't be copied, so it is checked only.": "這種 PDF 表單無法製作副本，所以只檢查。",
    "No copy was made: the file takes too long to check.": "沒有製作副本：這個檔案檢查太久。",
    "No copy was made: hidden text is also in another part of the file.": "沒有製作副本：檔案的其他部分也有隱藏文字。",
    "No copy was made: the hidden text couldn't be removed with a result that passes the check.":
        "沒有製作副本：無法移除隱藏文字並通過檢查。",
    "No copy was made: the second check still found hidden text.": "沒有製作副本：再次檢查時仍找到隱藏文字。",
    "No copy was made: the second check did not finish.": "沒有製作副本：再次檢查沒有完成。",
    # what the copy loses or keeps
    "⚠ Warning: each page listed becomes a picture and loses its comments, links and form fields. Page numbers: %1.": "⚠ 警告：下列頁面會變成圖片，註解、連結與表單欄位會消失。頁碼：%1。",
    "Traces of hidden text stay visible. Page numbers: %1.": "仍看得到隱藏文字的痕跡。頁碼：%1。",
    "Faint text is removed too.": "淡色文字也會移除。", "Faint text stays.": "淡色文字會保留。",
    "Removed: document properties and text for screen readers.": "會移除：文件屬性、供螢幕閱讀器使用的文字。",
    "Not removed, if present: attachments, scripts, picture metadata, and comments on pages that stay text.":
        "若有以下項目，不會移除：附件、指令碼、圖片的中繼資料，以及未變成圖片頁面上的註解。",
    # the list
    "Page %N1 (%N2)": "第 %1 頁（%2）", "Page %N1": "第 %1 頁", "Pages with unapplied redaction (%1)": "有未套用塗黑標記的頁面（%1）",
    "Still elsewhere in the copy (%1)": "仍在副本的其他地方（%1）", "Not checked (%1)": "未檢查（%1）",
    "Part of the result was missing or cut off.": "檢查結果有一部分遺失或被截斷。",
    # about the check
    "About the check": "關於檢查",
    "The check looks for text that is covered, not drawn, the same colour as its background, too small, outside the page, or without a shape.":
        "檢查會尋找被蓋住、未顯示、與背景同色、太小、在頁面之外或沒有字形的文字。",
    "It also lists faint (very pale) text, text that programs read differently from the page, and searchable text on scans.":
        "另外也會列出淡色（顏色極淺）的文字、程式讀到的內容與頁面不同的文字，以及掃描頁的可搜尋文字。",
    "For example, it does not find: a font that shows one letter and reads as another; a changed reading order; text cut to a thin strip or lost "
    "in a busy picture; faint text drawn as shapes; anything another viewer draws differently.":
        "例如，它找不到：顯示一個字母、讀出另一個字母的字型；被改動的閱讀順序；被裁成細條或混在雜亂圖片中的文字；以圖形畫成的淡色文字；其他檢視器會畫得不同的內容。",
    "\"No hidden text found\" is about these checks only.": "「沒有找到隱藏文字」只代表這些檢查的結果。",
    "A file built to attack the program that reads it could make the check report nothing.": "刻意攻擊讀檔程式的檔案，可能讓檢查什麼都沒回報。",
    "The copy leaves the empty space, which can show how long a text was, and fonts that list the characters used.":
        "副本會留下空白處，可能看得出原文字的長度；也會保留列出所用字元的字型。",
    "The original file is never changed.": "原始檔絕不會被更改。",
})
for _en, _zh in {
    "Not drawn": "未顯示", "Covered": "被蓋住", "Same colour as background": "與背景同色", "Too small to read": "太小而看不清", "Outside the page": "在頁面之外",
    "Letters with no shape": "沒有字形的文字", "Faint": "淡色", "Hidden": "隱藏", "Programs read other text": "程式讀到不同的文字", "Searchable text on a scan": "掃描頁的可搜尋文字",
}.items():
    _add(f"{_en}: %1", f"{_zh}：%1")
    _add(f"{_en}: (text can't be listed)", f"{_zh}：（無法列出文字）")
for _en, _zh in {
    "nothing checked": "整頁未檢查", "part of the page can't be read": "頁面有一部分無法讀取", "replacement text can't be compared": "無法比對取代文字",
    "text inside a font": "字型內的文字", "text inside a pattern": "圖樣內的文字", "text of a comment": "註解的文字",
    "text in a hidden comment or form field": "隱藏的註解或表單欄位中的文字", "comments and form fields": "註解與表單欄位",
    "content nested too deeply": "巢狀太深的內容", "some text": "部分文字", "too much overlapping text": "重疊的文字太多", "text used to cut out pictures": "用來裁切圖片的文字",
    "another part of the file": "檔案的其他部分",
}.items():
    _add(f"Page %1: {_en}", f"第 %1 頁：{_zh}")
    _add(f"Pages %1: {_en}", f"第 %1 頁：{_zh}")
for _en, _zh in {
    "a comment": "註解", "a form field": "表單欄位", "a link": "連結", "a description for screen readers": "供螢幕閱讀器使用的描述", "a script": "指令碼",
    "another property": "其他屬性", "a bookmark title": "書籤標題", "an attached file": "附件", "other data in the file": "檔案內的其他資料",
    "a drawing that no page shows": "未顯示在任何頁面的圖形", "a property list in a page": "頁面內的屬性清單", "another part of the file": "檔案的其他部分",
}.items():
    _add(f"In {_en}: %1", f"{_zh}：%1")
for _en, _zh in {
    "attached files": "附件", "unused drawings (too many)": "未使用的圖形（太多）", "the rest of a very large file": "超大檔案的其餘部分",
    "another part of the file": "檔案的其他部分",
}.items():
    _add(f"Not searched for removed text: {_en}", f"未搜尋移除的文字：{_zh}")
