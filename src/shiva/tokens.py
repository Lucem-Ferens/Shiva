"""Design tokens: spacing, type, radii, targets, timing and light/dark colours.

Qt-free except `theme_from_palette`, which only reads a palette object. Values here are the single source for style sheets;
`tests/test_tokens.py` checks the contrast of every pair that is used for text, icons, borders and focus rings.
"""
from __future__ import annotations

from string import Template

SPACE = {1: 4, 2: 8, 3: 12, 4: 16, 5: 24, 6: 32}
RADIUS = {"control": 4, "card": 8}
TARGET = {"button_h": 32, "check_h": 24, "radio_h": 28, "menu_btn": 32, "nav_h": 34}
SCROLLBAR_W = 12          # width of the thin scroll bar (handle only, no arrow buttons)
CONTROL_CONTENT_H = 22   # content height inside the 1 px border and 4 px padding: buttons and one-line fields are 32 px tall
FOCUS = {"width": 2, "gap": 2}
BAR_W = 4               # thickness of every coloured bar: result banner edge, progress bar
PROGRESS_TRACK = "rgba(0, 0, 0, 51)"  # progress bar track (20 % black)
SIDEBAR_W = 220
SIDEBAR_ICON_W = 60      # sidebar width when the window is narrow: icons only
SIDEBAR_COLLAPSE_W = 760  # window width below which the sidebar shows icons only
NARROW_W = 700          # content width below which the Type and Size columns are hidden
COMPACT_H = 520         # content height below which the scope line and the step lists are left out

# name: (px, line px, weight)
TYPE = {
    "caption": (12, 16, 400),
    "body": (14, 20, 400),
    "body-strong": (14, 20, 600),
    "section": (18, 24, 600),
    "title": (20, 28, 600),
}
FONT_FAMILY = '"Segoe UI Variable", "Segoe UI", "Microsoft JhengHei UI", sans-serif'
FONT_MONO = '"Cascadia Mono", Consolas, "Microsoft JhengHei UI", monospace'   # figures only, never sentences

FEEDBACK_MS = 100       # a visible reaction to a click
BUSY_AFTER_MS = 1000    # show a working indicator after this
LONG_RUN_S = 10         # show N of M and Cancel beyond this
CLIPBOARD_CLEAR_S = 30  # a copied generated password is cleared from the clipboard after this many seconds
CONFIRM_DELAY_MS = 500  # the destructive button of a confirmation stays disabled this long

COLORS = {
    "light": {
        "text": "#111111", "text-secondary": "#555555", "accent": "#075985", "success": "#166534",
        "warning": "#92400E", "error": "#B91C1C", "border": "#767676", "bg": "#F5F5F5", "surface": "#FFFFFF",
        "on-accent": "#FFFFFF", "on-error": "#FFFFFF",
        "side": "#EDEDED", "surface-strong": "#E8E8E8", "selected": "#E4E4E4", "line": "#D4D4D4", "warning-bg": "#FFFBEB",
        "accent-hover": "#0C4A6E", "accent-press": "#082F49", "error-hover": "#991B1B", "surface-hover": "#D9D9D9",
        "primary": "#171717", "on-primary": "#FFFFFF", "primary-hover": "#333333", "primary-press": "#4D4D4D",
        "sunken": "#EFEFEF", "progress": "#0071E2", "tape": "#D0D0D0",
        # decoration only (never for text that carries meaning)
        "disabled-text": "#5E5E5E",
    },
    "dark": {
        "text": "#EDEDED", "text-secondary": "#A0A0A0", "accent": "#38BDF8", "success": "#4ADE80",
        "warning": "#FCD34D", "error": "#F87171", "border": "#808080", "bg": "#161616", "surface": "#1C1C1C",
        "on-accent": "#06223A", "on-error": "#111111",
        "side": "#121212", "surface-strong": "#242424", "selected": "#2C2C2C", "line": "#2E2E2E", "warning-bg": "#1F1D17",
        "accent-hover": "#7DD3FC", "accent-press": "#0EA5E9", "error-hover": "#FECACA", "surface-hover": "#333333",
        "primary": "#F0F0F0", "on-primary": "#111111", "primary-hover": "#D6D6D6", "primary-press": "#B8B8B8",
        "sunken": "#101010", "progress": "#0071E2", "tape": "#303030",
        "disabled-text": "#909090",
    },
}

# Black layer drawn over the window behind a modal dialog (opacity per theme); not a colour token because it has alpha.
SCRIM_ALPHA = {"light": 0.40, "dark": 0.55}


def _lin(c: int) -> float:
    v = c / 255
    return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4


def luminance(hex_color: str) -> float:
    h = hex_color.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    return 0.2126 * _lin(r) + 0.7152 * _lin(g) + 0.0722 * _lin(b)


def contrast(fg: str, bg: str) -> float:
    """WCAG 2 contrast ratio of two #rrggbb colours."""
    a, b = luminance(fg), luminance(bg)
    hi, lo = max(a, b), min(a, b)
    return (hi + 0.05) / (lo + 0.05)


def theme_from_palette(palette) -> str:
    """'dark' when the window background of a QPalette is dark, else 'light' (follow the system theme)."""
    return "dark" if palette.window().color().lightness() < 128 else "light"


_QSS = Template("""
QWidget#side { background: $side; border-right: 1px solid $line; }
QToolButton#nav { border: 1px solid transparent; border-radius: ${r_nav}px; padding: 0 ${s3}px; background: transparent; }
QToolButton#nav:hover { background: $surface; }
QToolButton#nav:checked { background: $surface; border: 1px solid $border; }
QToolButton#nav QLabel { color: $text_secondary; background: transparent; }
QToolButton#nav:checked QLabel { color: $text; font-weight: 600; }
QToolButton#nav:focus { border: ${f_width}px solid $accent; }
QLabel#brand { font-size: ${t_section}px; font-weight: 600; }
QFrame#sideRule { background: $line; border: 0; max-height: 1px; min-height: 1px; }
QLabel#navCaption { color: $text_secondary; padding: ${s2}px ${s3}px 0 ${s3}px; }
QPushButton { border: 1px solid $line; border-radius: ${r_control}px; padding: ${s1}px ${s4}px; background: $surface_strong; color: $text; }
QPushButton:hover { background: $surface_hover; }
QPushButton:pressed { background: $selected; }
QPushButton[kbFocus="true"]:focus { border: ${f_width}px solid $accent; }
QPushButton:disabled { color: $disabled_text; border: 1px dashed $line; background: $bg; }
QPushButton[primary="true"] { background: $primary; color: $on_primary; border-color: $primary; font-weight: 600; }
QPushButton[primary="true"]:hover { background: $primary_hover; border-color: $primary_hover; }
QPushButton[primary="true"]:pressed { background: $primary_press; border-color: $primary_press; }
QPushButton[primary="true"]:disabled { background: $surface_strong; color: $disabled_text; border: 1px dashed $line; }
QPushButton[danger="true"] { background: $error; color: $on_error; border-color: $error; font-weight: 600; }
QPushButton[danger="true"]:hover, QPushButton[danger="true"]:pressed { background: $error_hover; border-color: $error_hover; }
QPushButton[danger="true"]:disabled { background: $surface_strong; color: $disabled_text; border: 1px dashed $line; }
QPushButton[primary="true"][kbFocus="true"]:focus { border: ${f_width}px solid $on_primary; }
QPushButton[danger="true"][kbFocus="true"]:focus { border: ${f_width}px solid $on_error; }
QPushButton:flat { border: 0; background: transparent; padding: 0; }
QPushButton, QLineEdit, QSpinBox, QComboBox { min-height: ${ctl_h}px; }
QLineEdit, QSpinBox, QComboBox, QPlainTextEdit { border: 1px solid $border; border-radius: ${r_control}px; padding: ${s1}px ${s2}px; background: $sunken; color: $text; }
QLineEdit:hover, QSpinBox:hover, QComboBox:hover, QPlainTextEdit:hover { border-color: $text_secondary; }
QLineEdit:focus, QSpinBox:focus, QComboBox:focus, QPlainTextEdit:focus { border: ${f_width}px solid $accent; }
QLineEdit:disabled, QSpinBox:disabled, QComboBox:disabled, QPlainTextEdit:disabled { background: $bg; border: 1px dashed $line; color: $disabled_text; }
QLineEdit[invalid="true"] { border: 1px solid $error; }
QLineEdit[invalid="true"]:focus { border: ${f_width}px solid $error; }
QTableWidget { border: 1px solid $line; border-radius: ${r_card}px; background: $surface; gridline-color: $line; selection-background-color: $selected; selection-color: $text; }
QTableWidget::item { border-bottom: 1px solid $line; }
QTableWidget::item:hover { background: $surface_strong; }
QHeaderView::section { background: $sunken; color: $text_secondary; border: 0; border-bottom: 1px solid $line; padding: ${s1}px ${s2}px; font-weight: 600; }
QHeaderView#selectAllHeader::section:first { padding-left: 34px; }
QLabel#keepQualityHint, QLabel#keepPartsHint, QLabel#uncleanHint, QLabel#warningNote { background: $warning_bg; color: $text; border: 1px solid $warning; border-radius: ${r_control}px; padding: ${s2}px ${s3}px; }
QGroupBox { border: 0; margin-top: ${s4}px; padding: 0; font-weight: 600; }
QGroupBox#settingsCard { border: 1px solid $line; border-radius: ${r_card}px; background: $surface; margin-top: ${s5}px; padding: ${s3}px; }
QGroupBox#settingsCard::title { subcontrol-origin: margin; subcontrol-position: top left; left: 0; padding: 0; font-size: ${t_section}px; font-weight: 600; }
QGroupBox#nextStepsGroup { border: 1px solid $line; border-radius: ${r_card}px; background: $surface; margin-top: ${s5}px; padding: ${s3}px; }
QFrame#optionCard { border: 1px solid $line; border-radius: ${r_card}px; background: $surface; }
QGroupBox::title { subcontrol-origin: margin; subcontrol-position: top left; left: 0; padding: 0; }
QLabel#confirmTitle { font-size: ${t_section}px; font-weight: 600; }
QListWidget#confirmItems { border: 1px solid $line; border-radius: ${r_card}px; background: $sunken; padding: ${s1}px; }
QListWidget#confirmItems:focus { border: ${f_width}px solid $accent; }
QListWidget#confirmItems::item { padding: ${s1}px 0; border-bottom: 1px solid $line; }
QPushButton#learnLink { color: $accent; text-decoration: underline; border: ${f_width}px solid transparent; background: transparent; padding: 0; min-height: 0; text-align: left; }
QPushButton#learnLink[kbFocus="true"]:focus { border: ${f_width}px solid $accent; }
QPushButton#learnLink[indent="true"] { padding-left: ${s5}px; }
QFrame#emptyDrop { border: 1px solid $line; border-radius: ${r_card}px; background: $sunken; }
QFrame#emptyDrop QLabel { background: transparent; }
QFrame#emptyPlate { background: $surface; border: 0; border-radius: ${r_card}px; }
QLabel#emptyHead { font-size: ${t_section}px; font-weight: 600; }
QLabel#emptySub { color: $text_secondary; }
QTableWidget[dropState="ok"], QFrame#emptyDrop[dropState="ok"] { border: 2px dashed $accent; border-radius: ${r_card}px; background: $selected; }
QTableWidget[dropState="refused"], QFrame#emptyDrop[dropState="refused"] { border: 2px dashed $error; border-radius: ${r_card}px; background: $warning_bg; }
QLabel#dropCue { color: $text; font-weight: 600; padding: ${s1}px; }
QToolButton#nav[dropTarget="true"] { background: $surface_strong; border: 2px dashed $accent; }
QLabel#resultBanner { background: $surface; border: 1px solid $line; border-left: ${bar_w}px solid $border; border-radius: ${r_control}px; padding: ${s2}px ${s3}px; }
QLabel#resultBanner[level="success"] { border-left-color: $success; }
QLabel#resultBanner[level="warning"] { border-left-color: $warning; background: $warning_bg; }
QLabel#resultBanner[level="error"] { border-left-color: $error; }
QProgressBar { border: 0; background: $progress_track; max-height: ${bar_w}px; min-height: ${bar_w}px; border-radius: ${bar_r}px; text-align: center; }
QProgressBar::chunk { background: $progress; border-radius: ${bar_r}px; }
QLabel#progressPct { background: $surface; color: $text; border: 1px solid $line; border-radius: ${r_control}px; padding: 0 ${s1}px; font-size: 11px; font-weight: 600; }
QRadioButton[segment="true"] { border: 1px solid $line; border-radius: ${r_control}px; padding: 0 ${s3}px; min-height: ${seg_h}px; max-height: ${seg_h}px; color: $text_secondary; background: transparent; }
QRadioButton[segment="true"]:hover { background: $surface_strong; }
QRadioButton[segment="true"]:checked { background: $selected; border: 1px solid $border; color: $text; font-weight: 600; }
QRadioButton[segment="true"][kbFocus="true"]:focus { border: ${f_width}px solid $accent; }
QRadioButton[segment="true"]::indicator { width: 0; height: 0; }
QLabel#pageTitle { font-size: ${t_title}px; font-weight: 600; }
QLabel#pageScope, QLabel#shredAfterReason { color: $text_secondary; }
QLabel#statusWarning { color: $warning; }
QScrollBar:vertical { background: transparent; width: ${sb}px; margin: 0; }
QScrollBar:horizontal { background: transparent; height: ${sb}px; margin: 0; }
QScrollBar::handle:vertical { background: $border; border-radius: ${r_control}px; min-height: 24px; margin: 2px; }
QScrollBar::handle:horizontal { background: $border; border-radius: ${r_control}px; min-width: 24px; margin: 2px; }
QScrollBar::handle:vertical:hover, QScrollBar::handle:horizontal:hover, QScrollBar::handle:vertical:pressed, QScrollBar::handle:horizontal:pressed { background: $text_secondary; }
QScrollBar::handle:vertical:disabled, QScrollBar::handle:horizontal:disabled { background: transparent; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; background: none; border: none; }
QScrollBar::add-page, QScrollBar::sub-page { background: none; }
QLabel#fieldLabel { font-weight: 600; }
QLabel#statusError { color: $error; font-weight: 600; }
""")


def palette_roles(theme: str) -> dict[str, str]:
    """Qt palette role -> colour for one theme, so native widgets (check boxes, menus, scroll bars) follow the tokens."""
    c = COLORS[theme]
    return {"Window": c["bg"], "WindowText": c["text"], "Base": c["surface"], "AlternateBase": c["surface-strong"],
            "Text": c["text"], "Button": c["surface"], "ButtonText": c["text"], "Highlight": c["selected"],
            "HighlightedText": c["text"], "PlaceholderText": c["text-secondary"], "Link": c["accent"],
            "ToolTipBase": c["surface"], "ToolTipText": c["text"], "Mid": c["border"]}


def stylesheet(theme: str) -> str:
    """Style sheet text for one theme, built only from the tokens above."""
    c = {k.replace("-", "_"): v for k, v in COLORS[theme].items()}
    return _QSS.substitute(c, r_control=RADIUS["control"], r_card=RADIUS["card"], s1=SPACE[1], s2=SPACE[2], s3=SPACE[3],
                           s4=SPACE[4], s5=SPACE[5], f_width=FOCUS["width"], bar_w=BAR_W, bar_r=BAR_W // 2, r_nav=6, seg_h=TARGET["button_h"], progress_track=PROGRESS_TRACK, ctl_h=CONTROL_CONTENT_H, sb=SCROLLBAR_W, t_section=TYPE["section"][0], t_title=TYPE["title"][0])
