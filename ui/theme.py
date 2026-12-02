"""
ui/theme.py
───────────
One set of design tokens per theme, and the CSS that applies them.

How dark mode works:
  Streamlit's own theme stays "light" in config.toml. The dark theme is
  this app's own CSS, switched by a toggle kept in session state. That
  keeps the switch instant (no page reload, no lost result), and lets
  Python pass the same colors to the chart. Data tables are plain HTML
  (see ui/html.py) so they follow the theme too.
"""

from __future__ import annotations

import streamlit as st

LIGHT = {
    "name": "light",
    "bg": "#FAF9F6",
    "surface": "#FFFFFF",
    "surface2": "#F3F1EC",
    "sidebar": "#F4F2ED",
    "border": "#E6E2DA",
    "border_strong": "#D6D1C6",
    "text": "#1A1D21",
    "muted": "#6B7079",
    "faint": "#9A9EA6",
    "accent": "#0F5C5C",
    "accent_text": "#FFFFFF",
    "accent_soft": "rgba(15, 92, 92, 0.08)",
    "up": "#15803D",
    "down": "#B42318",
    "hold": "#A15C07",
    "up_soft": "rgba(21, 128, 61, 0.10)",
    "down_soft": "rgba(180, 35, 24, 0.09)",
    "hold_soft": "rgba(161, 92, 7, 0.10)",
    "candle_up": "#16A34A",
    "candle_down": "#DC2626",
    "grid": "rgba(26, 29, 33, 0.05)",
    "shadow": "0 1px 2px rgba(26, 29, 33, 0.04), 0 4px 16px rgba(26, 29, 33, 0.04)",
}

DARK = {
    "name": "dark",
    "bg": "#0F1214",
    "surface": "#161A1D",
    "surface2": "#1D2226",
    "sidebar": "#13171A",
    "border": "#262C31",
    "border_strong": "#343B41",
    "text": "#ECEAE5",
    "muted": "#9BA3AB",
    "faint": "#6C747C",
    "accent": "#3AA79D",
    "accent_text": "#0F1214",
    "accent_soft": "rgba(58, 167, 157, 0.12)",
    "up": "#3CC274",
    "down": "#F0625A",
    "hold": "#E3A43B",
    "up_soft": "rgba(60, 194, 116, 0.13)",
    "down_soft": "rgba(240, 98, 90, 0.13)",
    "hold_soft": "rgba(227, 164, 59, 0.13)",
    "candle_up": "#22C55E",
    "candle_down": "#EF4444",
    "grid": "rgba(236, 234, 229, 0.05)",
    "shadow": "0 1px 2px rgba(0, 0, 0, 0.3), 0 4px 16px rgba(0, 0, 0, 0.25)",
}

SERIF = "'Instrument Serif', 'Times New Roman', serif"
SANS = "'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif"


def current() -> dict:
    return DARK if st.session_state.get("dark_mode") else LIGHT


def inject_css(t: dict) -> None:
    """Apply the whole look. Called once per run, before anything renders."""
    st.markdown(f"<style>{_css(t)}</style>", unsafe_allow_html=True)


def _css(t: dict) -> str:
    return f"""
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=Instrument+Serif:ital@0;1&display=swap');

:root {{ color-scheme: {t['name']}; }}

/* ── Base surfaces and type ─────────────────────────────────────────── */
html, body, .stApp, [data-testid="stAppViewContainer"], [data-testid="stMain"] {{
    background: {t['bg']} !important;
    color: {t['text']};
    font-family: {SANS};
    font-feature-settings: "cv11" 1;
    -webkit-font-smoothing: antialiased;
}}
[data-testid="stHeader"] {{ background: transparent !important; }}
[data-testid="stToolbar"] button, [data-testid="stToolbar"] svg, [data-testid="stMainMenu"] svg {{ color: {t['muted']} !important; fill: {t['muted']}; }}
[data-testid="stDecoration"] {{ display: none; }}

.stApp p, .stApp li, .stApp label, .stApp input, .stApp textarea, .stApp button,
[data-testid="stMarkdownContainer"], [data-testid="stWidgetLabel"] p {{
    font-family: {SANS};
}}
.stApp, .stApp p, .stApp li, [data-testid="stMarkdownContainer"] {{ color: {t['text']}; }}
.stApp h1, .stApp h2, .stApp h3, .stApp h4 {{
    font-family: {SERIF} !important;
    font-weight: 400 !important;
    color: {t['text']} !important;
    letter-spacing: -0.01em;
}}
.stApp h1 {{ font-size: 2.6rem !important; }}
.stApp h2 {{ font-size: 2rem !important; }}
.stApp h3 {{ font-size: 1.5rem !important; }}
[data-testid="stCaptionContainer"], [data-testid="stCaptionContainer"] p,
.stApp small {{ color: {t['muted']} !important; }}
.stApp a {{ color: {t['accent']}; }}
.stApp hr {{ border-color: {t['border']} !important; background: {t['border']}; }}
[data-testid="stMarkdownContainer"] blockquote {{
    border-left: 2px solid {t['accent']}; color: {t['text']};
    padding: 2px 0 2px 14px; margin: 4px 0 14px 0;
}}

.block-container {{
    max-width: 1360px;
    padding-top: 2.4rem;
    padding-bottom: 4rem;
}}

/* Heading anchor link icons are noise in an app */
[data-testid="stHeaderActionElements"], .stApp h1 a, .stApp h2 a, .stApp h3 a {{ display: none !important; }}

/* ── Sidebar ──────────────────────────────────────────────────────── */
[data-testid="stSidebar"] {{
    background: {t['sidebar']} !important;
    border-right: 1px solid {t['border']};
}}
[data-testid="stSidebar"] * {{ color: {t['text']}; }}
[data-testid="stSidebarHeader"] {{ padding-bottom: 0; }}
[data-testid="stSidebar"] [data-testid="stCaptionContainer"] p {{ color: {t['muted']} !important; }}
[data-testid="stSidebarCollapseButton"] svg, [data-testid="stExpandSidebarButton"] svg {{ color: {t['muted']}; }}
/* Sidebar open/close arrows are an icon font, not an SVG: theme them too,
   so the ">>" that brings the sidebar back stays visible in dark mode. */
[data-testid="stExpandSidebarButton"] [data-testid="stIconMaterial"],
[data-testid="stSidebarCollapseButton"] [data-testid="stIconMaterial"],
[data-testid="stExpandSidebarButton"] span, [data-testid="stSidebarCollapseButton"] span {{
    color: {t['text']} !important;
}}
[data-testid="stExpandSidebarButton"] {{
    background: {t['surface']} !important; border: 1px solid {t['border']} !important;
    border-radius: 10px !important;
}}
[data-testid="stExpandSidebarButton"]:hover {{ border-color: {t['accent']} !important; }}
[data-testid="stExpandSidebarButton"]:hover [data-testid="stIconMaterial"] {{ color: {t['accent']} !important; }}

.td-brand {{ display:flex; align-items:center; gap:10px; margin: 0 0 22px 0; }}
.td-brand-mark {{
    width: 30px; height: 30px; border-radius: 8px; background: {t['accent']};
    display:flex; align-items:center; justify-content:center;
}}
.td-brand-mark svg {{ display:block; }}
.td-brand-name {{ font-family: {SERIF}; font-size: 26px; line-height: 1; color: {t['text']}; }}
.td-side-label {{
    font-size: 11px; font-weight: 600; letter-spacing: .08em; text-transform: uppercase;
    color: {t['faint']} !important; margin: 18px 0 6px 2px;
}}

/* Navigation radio rendered as a quiet menu list */
[data-testid="stSidebar"] [role="radiogroup"] {{ gap: 2px; width: 100%; }}
[data-testid="stSidebar"] [role="radiogroup"] > div {{ width: 100%; }}
[data-testid="stSidebar"] [data-testid="stRadioOption"] {{
    padding: 8px 12px; border-radius: 9px; margin: 0; width: 100%;
    transition: background .15s ease; cursor: pointer;
}}
[data-testid="stSidebar"] [data-testid="stRadioOption"]:hover {{ background: {t['accent_soft']}; }}
[data-testid="stSidebar"] [data-testid="stRadioOption"] > div > div:first-child {{ display: none; }}
[data-testid="stSidebar"] [data-testid="stRadioOption"] p {{ font-size: 14.5px; font-weight: 500; color: {t['muted']} !important; margin: 0; }}
[data-testid="stSidebar"] [data-testid="stRadioOption"][data-selected="true"] {{ background: {t['accent_soft']}; }}
[data-testid="stSidebar"] [data-testid="stRadioOption"][data-selected="true"] p {{ color: {t['accent']} !important; font-weight: 600; }}

/* ── Inputs ───────────────────────────────────────────────────────── */
[data-baseweb="input"], [data-baseweb="base-input"], [data-baseweb="textarea"],
[data-baseweb="select"] > div, [data-testid="stNumberInputContainer"] {{
    background: {t['surface']} !important;
    border-color: {t['border']} !important;
    border-radius: 10px !important;
}}
[data-baseweb="input"] input, [data-baseweb="base-input"] input, textarea,
[data-baseweb="select"] div, [data-baseweb="select"] input {{
    color: {t['text']} !important;
    -webkit-text-fill-color: {t['text']};
    background: transparent !important;
}}
input::placeholder, textarea::placeholder {{ color: {t['faint']} !important; -webkit-text-fill-color: {t['faint']}; }}
[data-baseweb="select"] svg {{ color: {t['muted']}; }}
[data-testid="stNumberInputContainer"] button {{ background: {t['surface2']} !important; color: {t['text']} !important; border-color: {t['border']} !important; }}
[data-testid="stForm"] {{ border: none !important; padding: 0 !important; }}

/* Streamlit 1.5x+ widgets (react-aria): input groups, dropdowns, checkboxes */
[data-testid="stSelectbox"] [role="group"], [data-testid="stMultiSelect"] [role="group"],
[data-testid="stTextInputRootElement"], [data-testid="stNumberInput"] [role="group"],
[data-testid="stNumberInputContainer"], [data-testid="stTextArea"] [role="group"], [data-testid="stTextArea"] textarea,
[data-testid="stDateInput"] [role="group"] {{
    background: {t['surface']} !important;
    border-color: {t['border']} !important;
}}
[role="group"] input {{ background: transparent !important; color: {t['text']} !important; }}
[data-testid="stSelectboxVirtualDropdown"], [data-testid="stMultiSelectVirtualDropdown"] {{
    background: {t['surface']} !important; border-color: {t['border']} !important; color: {t['text']} !important;
}}
[data-testid="stSelectboxVirtualDropdown"] button, [data-testid="stSelectboxVirtualDropdown"] [role="option"] {{
    color: {t['text']} !important; border-color: transparent !important;
}}
[data-testid="stTextAreaRootElement"] {{ background: {t['surface']} !important; border-color: {t['border']} !important; }}
[data-testid="stMain"] [data-testid="stRadioOption"]:not([data-selected="true"]) > div > div:first-child {{
    background: {t['surface']} !important; border-color: {t['border_strong']} !important;
}}
[data-testid="stMain"] [data-testid="stRadioOption"]:not([data-selected="true"]) > div > div:first-child > div {{ background: transparent !important; }}
[data-testid="stCheckbox"] label:not([data-selected="true"]) > div:first-of-type {{
    background: {t['surface']} !important; border-color: {t['border_strong']} !important;
}}
/* st.toggle shares the checkbox markup; its track is the box that holds a knob */
[data-testid="stCheckbox"] label:not([data-selected="true"]) > div:first-of-type:has(> div) {{
    background: {t['border_strong']} !important;
}}

/* "Press Enter to submit form" hint that sits over the ticker you type */
[data-testid="InputInstructions"] {{ display: none !important; }}

/* Top-right ⋮ menu: themed, and without the "Made with Streamlit" line */
[data-testid="stMainMenuPopover"], [data-testid="stMainMenuPopover"] > div {{
    background: {t['surface']} !important; border: 1px solid {t['border']} !important;
    border-radius: 12px !important; box-shadow: {t['shadow']} !important;
}}
[data-testid="stMainMenuList"] {{ background: transparent !important; }}
[data-testid="stMainMenuList"] button, [data-testid="stMainMenuItemLabel"] {{ color: {t['text']} !important; background: transparent !important; }}
[data-testid="stMainMenuList"] button:hover {{ background: {t['accent_soft']} !important; }}
[data-testid="stMainMenuList"] ~ div {{ display: none !important; }}

/* Dropdown menus render in a portal at the end of <body> */
[data-baseweb="popover"] > div, [data-baseweb="popover"] ul, [role="listbox"] {{
    background: {t['surface']} !important; color: {t['text']} !important;
    border-color: {t['border']} !important;
}}
[data-baseweb="popover"] li, [role="option"] {{ color: {t['text']} !important; background: transparent; }}
[data-baseweb="popover"] li:hover, [role="option"][aria-selected="true"], [role="option"]:hover {{ background: {t['accent_soft']} !important; }}
[data-baseweb="tooltip"] div, [data-testid="stTooltipContent"] {{ background: {t['surface2']} !important; color: {t['text']} !important; }}

/* Checkbox, toggle, slider labels and marks */
[data-testid="stCheckbox"] label span, [data-testid="stToggle"] label span {{ border-color: {t['border_strong']}; }}
[data-testid="stSliderTickBarMin"], [data-testid="stSliderTickBarMax"], [data-testid="stSliderThumbValue"] {{ color: {t['muted']} !important; }}

/* ── Buttons ──────────────────────────────────────────────────────── */
.stButton > button, .stDownloadButton > button, [data-testid="stFormSubmitButton"] > button {{
    border-radius: 999px; font-weight: 600; font-size: 14px;
    padding: 0.45rem 1.1rem; transition: all .15s ease; box-shadow: none;
}}
[data-testid="stBaseButton-secondary"], [data-testid="stBaseButton-secondaryFormSubmit"] {{
    background: {t['surface']} !important; color: {t['text']} !important;
    border: 1px solid {t['border']} !important;
}}
[data-testid="stBaseButton-secondary"]:hover, [data-testid="stBaseButton-secondaryFormSubmit"]:hover {{
    border-color: {t['accent']} !important; color: {t['accent']} !important;
}}
[data-testid="stBaseButton-secondary"] p {{ color: inherit !important; }}
[data-testid="stBaseButton-primary"], [data-testid="stBaseButton-primaryFormSubmit"] {{
    background: {t['accent']} !important; color: {t['accent_text']} !important; border: none !important;
}}
[data-testid="stBaseButton-primary"] p, [data-testid="stBaseButton-primaryFormSubmit"] p {{ color: {t['accent_text']} !important; }}
[data-testid="stBaseButton-primary"]:hover, [data-testid="stBaseButton-primaryFormSubmit"]:hover {{ filter: brightness(1.08); }}

/* Landing chips */
.st-key-td_chips .stButton > button {{
    width: 100%; padding: 0.6rem 0.9rem; border-radius: 14px;
    background: {t['surface']} !important; border: 1px solid {t['border']} !important;
    box-shadow: {t['shadow']};
}}
.st-key-td_chips .stButton > button:hover {{ transform: translateY(-1px); border-color: {t['accent']} !important; }}

/* ── Tabs ─────────────────────────────────────────────────────────── */
[data-testid="stTabs"] [role="tablist"] {{ gap: 28px; border-bottom: 1px solid {t['border']}; background: transparent; }}
[data-testid="stTab"] {{ background: transparent !important; padding: 10px 0 !important; }}
[data-testid="stTab"] p {{ font-size: 14.5px !important; font-weight: 500; color: {t['muted']} !important; }}
[data-testid="stTab"]:hover p {{ color: {t['text']} !important; }}
[data-testid="stTab"][data-selected="true"] p {{ color: {t['text']} !important; font-weight: 600; }}
[data-testid="stTab"][data-selected="true"] > div[data-rac] {{ background: {t['accent']} !important; }}
[data-testid="stTabs"] [role="tabpanel"] {{ padding-top: 20px; }}

/* ── Expanders, containers, alerts ───────────────────────────────── */
[data-testid="stExpander"] details {{
    background: {t['surface']}; border: 1px solid {t['border']} !important; border-radius: 12px;
}}
[data-testid="stExpander"] summary, [data-testid="stExpander"] details[open] summary,
[data-testid="stExpander"] summary:focus, [data-testid="stExpander"] summary:active {{
    color: {t['text']} !important; background: transparent !important; border-radius: 12px;
}}
[data-testid="stExpander"] summary p {{ color: inherit !important; }}
[data-testid="stExpander"] summary:hover {{ color: {t['accent']} !important; }}
[data-testid="stExpander"] summary svg {{ color: {t['muted']}; }}
[data-testid="stVerticalBlockBorderWrapper"]:has(> div > [data-testid="stVerticalBlock"]) {{ border-color: {t['border']} !important; }}
[data-testid="stAlertContainer"] {{ border-radius: 12px; }}
[data-testid="stAlertContentInfo"], [data-testid="stAlertContentWarning"],
[data-testid="stAlertContentError"], [data-testid="stAlertContentSuccess"] {{ color: {t['text']} !important; }}
[data-testid="stAlertContentInfo"] p, [data-testid="stAlertContentWarning"] p,
[data-testid="stAlertContentError"] p, [data-testid="stAlertContentSuccess"] p {{ color: {t['text']} !important; }}
[data-testid="stSpinner"] p, [data-testid="stSpinner"] div {{ color: {t['muted']} !important; }}
[data-testid="stProgress"] > div > div > div {{ background: {t['border']}; }}
[data-testid="stProgress"] > div > div > div > div {{ background: {t['accent']} !important; }}
[data-testid="stProgress"] p {{ color: {t['muted']} !important; font-size: 12.5px; }}
[data-testid="stMetricValue"] {{ font-family: {SERIF}; font-weight: 400; color: {t['text']}; }}
[data-testid="stMetricLabel"] p {{ color: {t['muted']}; }}
[data-testid="stElementToolbar"] {{ display: none; }}
iframe {{ color-scheme: {t['name']}; }}

/* ── Building blocks (rendered by ui/html.py) ─────────────────────── */
.td-card {{
    background: {t['surface']}; border: 1px solid {t['border']}; border-radius: 16px;
    padding: 20px 22px; box-shadow: {t['shadow']};
}}
.td-eyebrow {{
    font-size: 11px; font-weight: 600; letter-spacing: .09em; text-transform: uppercase;
    color: {t['faint']}; margin-bottom: 8px;
}}
.td-muted {{ color: {t['muted']}; }}
.td-up {{ color: {t['up']} !important; }}
.td-down {{ color: {t['down']} !important; }}

.td-hero h1 {{ font-size: 4.2rem !important; line-height: 1.02; margin: 0 0 14px 0; padding: 0; }}
.td-hero h1 em {{ color: {t['accent']}; font-style: italic; }}
.td-hero p.lead {{ font-size: 18px; line-height: 1.55; color: {t['muted']}; max-width: 640px; margin: 0; }}

.td-step {{ height: 100%; }}
.td-step .num {{ font-family: {SERIF}; font-size: 34px; color: {t['accent']}; line-height: 1; }}
.td-step .title {{ font-weight: 600; font-size: 15.5px; margin: 10px 0 6px 0; color: {t['text']}; }}
.td-step .body {{ font-size: 14px; line-height: 1.55; color: {t['muted']}; }}

.td-quote-name {{ font-family: {SERIF}; font-size: 2.5rem; line-height: 1.05; color: {t['text']}; margin: 0; }}
.td-quote-meta {{ font-size: 13.5px; color: {t['muted']}; margin-top: 6px; }}
.td-quote-meta b {{ color: {t['text']}; font-weight: 600; letter-spacing: .02em; }}
.td-price {{ font-family: {SERIF}; font-size: 3.6rem; line-height: 1; color: {t['text']}; margin: 18px 0 6px 0; }}
.td-change {{ font-size: 15px; font-weight: 600; }}
.td-change span.when {{ color: {t['muted']}; font-weight: 500; margin-left: 6px; }}

.td-pill {{
    display: inline-flex; align-items: center; gap: 7px;
    padding: 5px 12px; border-radius: 999px; font-size: 13px; font-weight: 700;
    letter-spacing: .05em;
}}
.td-pill .dot {{ width: 7px; height: 7px; border-radius: 50%; background: currentColor; }}
.td-pill.buy {{ background: {t['up_soft']}; color: {t['up']}; }}
.td-pill.sell {{ background: {t['down_soft']}; color: {t['down']}; }}
.td-pill.hold {{ background: {t['hold_soft']}; color: {t['hold']}; }}

.td-verdict-row {{ display:flex; align-items:center; justify-content:space-between; gap:10px; }}
.td-stat-pair {{ display:flex; gap: 16px; margin-top: 14px; }}
.td-stat-pair .k {{ font-size: 12px; color: {t['muted']}; }}
.td-stat-pair .v {{ font-family: {SERIF}; font-size: 25px; color: {t['text']}; line-height: 1.1; }}
.td-verdict {{ padding: 16px 16px 14px 16px; }}
.td-verdict .td-signal {{ font-size: 13px; padding: 5px 0; }}
.td-bar {{ height: 4px; border-radius: 4px; background: {t['surface2']}; overflow: hidden; margin-top: 6px; }}
.td-bar > div {{ height: 100%; background: {t['accent']}; border-radius: 4px; }}

.td-signals {{ margin-top: 18px; border-top: 1px solid {t['border']}; padding-top: 12px; }}
.td-signal {{ display:flex; justify-content:space-between; align-items:center; padding: 7px 0; font-size: 13.5px; }}
.td-signal .k {{ color: {t['muted']}; }}
.td-signal .v {{ font-weight: 600; display:flex; align-items:center; gap:7px; }}
.td-signal .v .dot {{ width: 7px; height: 7px; border-radius: 50%; }}
.td-signal .v.bullish {{ color: {t['up']}; }} .td-signal .v.bullish .dot {{ background: {t['up']}; }}
.td-signal .v.bearish {{ color: {t['down']}; }} .td-signal .v.bearish .dot {{ background: {t['down']}; }}
.td-signal .v.neutral {{ color: {t['hold']}; }} .td-signal .v.neutral .dot {{ background: {t['hold']}; }}
.td-signal .v.na {{ color: {t['faint']}; }} .td-signal .v.na .dot {{ background: {t['faint']}; }}
.td-disclaimer {{ font-size: 11.5px; line-height: 1.45; color: {t['faint']}; margin-top: 14px; }}

.td-tag {{
    display:inline-block; padding: 3px 10px; border-radius: 999px; font-size: 12px; font-weight: 600;
    margin: 2px 6px 2px 0;
}}
.td-tag.bullish {{ background: {t['up_soft']}; color: {t['up']}; }}
.td-tag.bearish {{ background: {t['down_soft']}; color: {t['down']}; }}
.td-tag.neutral {{ background: {t['hold_soft']}; color: {t['hold']}; }}
.td-tag.na {{ background: {t['surface2']}; color: {t['muted']}; }}
.td-kv-label {{ font-size: 12px; color: {t['muted']}; margin-right: 4px; }}

.td-stats {{ display:grid; grid-template-columns: repeat(4, minmax(0,1fr)); gap: 0; border-top: 1px solid {t['border']}; }}
.td-stats > div {{ padding: 14px 0 14px 0; border-bottom: 1px solid {t['border']}; }}
.td-stats .k {{ font-size: 12.5px; color: {t['muted']}; }}
.td-stats .v {{ font-feature-settings: "tnum" 1; font-size: 16px; font-weight: 600; color: {t['text']}; margin-top: 3px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
.td-stats .d {{ font-size: 11.5px; color: {t['faint']}; margin-top: 2px; }}

.td-section-title {{ font-family: {SERIF}; font-size: 1.75rem; color: {t['text']}; margin: 8px 0 12px 0; }}
.td-subtitle {{ font-weight: 600; font-size: 15px; color: {t['text']}; margin: 4px 0 10px 0; }}
.td-prose {{ font-size: 15.5px; line-height: 1.7; color: {t['text']}; }}
.td-list {{ margin: 0; padding-left: 0; list-style: none; }}
.td-list li {{ position: relative; padding: 0 0 10px 18px; font-size: 14.5px; line-height: 1.6; color: {t['text']}; }}
.td-list li::before {{ content: ""; position: absolute; left: 2px; top: 10px; width: 6px; height: 6px; border-radius: 50%; background: {t['faint']}; }}
.td-list.up li::before {{ background: {t['up']}; }}
.td-list.down li::before {{ background: {t['down']}; }}
.td-case-head {{ display:flex; align-items:center; gap:8px; font-weight: 600; font-size: 15px; margin-bottom: 12px; }}

table.td-table {{ width: 100%; border-collapse: collapse; font-size: 13.5px; }}
table.td-table td.num {{ font-feature-settings: "tnum" 1; }}
.td-table-wrap {{ overflow-x: auto; border: 1px solid {t['border']}; border-radius: 12px; background: {t['surface']}; }}
.td-table-wrap.scroll {{ max-height: 460px; overflow-y: auto; }}
table.td-table th {{
    text-align: left; font-weight: 600; font-size: 11.5px; letter-spacing: .06em; text-transform: uppercase;
    color: {t['muted']}; padding: 11px 14px; border-bottom: 1px solid {t['border']};
    position: sticky; top: 0; background: {t['surface']}; z-index: 1; white-space: nowrap;
}}
table.td-table td {{ padding: 11px 14px; border-bottom: 1px solid {t['border']}; color: {t['text']}; white-space: nowrap; }}
table.td-table tr:last-child td {{ border-bottom: none; }}
table.td-table tr:hover td {{ background: {t['accent_soft']}; }}
table.td-table td.num, table.td-table th.num {{ text-align: right; }}
table.td-table tr.subject td {{ font-weight: 600; }}

.td-agent-row {{ display:flex; align-items:center; justify-content:space-between; padding: 9px 0; border-bottom: 1px solid {t['border']}; font-size: 14px; }}
.td-agent-row:last-child {{ border-bottom: none; }}
.td-agent-row .s {{ color: {t['muted']}; font-size: 13px; }}
.td-agent-row .s.done {{ color: {t['up']}; }}
.td-agent-row .s.run {{ color: {t['accent']}; }}

.td-footer {{ margin-top: 48px; padding-top: 18px; border-top: 1px solid {t['border']}; font-size: 12px; color: {t['faint']}; }}

@media (max-width: 900px) {{
    .td-hero h1 {{ font-size: 2.8rem !important; }}
    .td-price {{ font-size: 2.8rem; }}
    .td-stats {{ grid-template-columns: repeat(2, minmax(0,1fr)); }}
}}
"""
