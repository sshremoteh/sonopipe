"""
Obsidian Studio design tokens and shared QSS helpers for Sonopipe.
High-contrast dark surfaces, crisp 1px borders, zero clutter.
"""

from __future__ import annotations

STUDIO = {
    # Surfaces
    "surface": "#09090B",
    "surface_dim": "#070709",
    "surface_container_low": "#101216",
    "surface_container": "#14171D",
    "surface_container_high": "#1C2028",
    "surface_container_highest": "#262B36",

    # Content
    "on_surface": "#F4F4F5",
    "on_surface_variant": "#A1A1AA",
    "muted": "#71717A",

    # Borders
    "outline": "#3F3F46",
    "outline_variant": "#27272A",

    # Primary accent (Crisp Sky/Cyan)
    "primary": "#0EA5E9",
    "on_primary": "#FFFFFF",
    "primary_container": "#0C4A6E",
    "on_primary_container": "#BAE6FD",

    # Secondary
    "secondary": "#A1A1AA",
    "secondary_container": "#27272A",
    "on_secondary_container": "#F4F4F5",

    # Semantic / Status
    "success": "#10B981",
    "success_container": "#064E3B",
    "on_success_container": "#A7F3D0",

    "warning": "#F59E0B",
    "error": "#EF4444",
    "error_container": "#7F1D1D",
    "on_error_container": "#FECACA",

    # Typography
    "font_sans": '"Inter", "Noto Sans", "Segoe UI", sans-serif',
    "font_mono": '"JetBrains Mono", "Roboto Mono", "Fira Code", monospace',
}

# Backwards-compatible alias for existing dialog imports
MD3 = STUDIO


def studio_base_stylesheet() -> str:
    """Shared Obsidian Studio dark-theme stylesheet for windows and dialogs."""
    c = STUDIO
    return f"""
        QMainWindow, QDialog {{
            background-color: {c['surface']};
            color: {c['on_surface']};
            font-family: {c['font_sans']};
        }}
        QWidget {{
            color: {c['on_surface']};
            font-family: {c['font_sans']};
        }}
        QLabel {{
            color: {c['on_surface']};
        }}
        QLineEdit, QSpinBox, QComboBox {{
            background-color: {c['surface_container_low']};
            color: {c['on_surface']};
            border: 1px solid {c['outline_variant']};
            border-radius: 8px;
            padding: 7px 10px;
            font-size: 13px;
            selection-background-color: {c['primary_container']};
            selection-color: {c['on_primary_container']};
        }}
        QLineEdit:focus, QSpinBox:focus, QComboBox:focus {{
            border: 1px solid {c['primary']};
        }}
        QComboBox::drop-down {{
            border: none;
            width: 24px;
        }}
        QComboBox QAbstractItemView {{
            background-color: {c['surface_container_high']};
            color: {c['on_surface']};
            border: 1px solid {c['outline_variant']};
            border-radius: 8px;
            padding: 4px;
            selection-background-color: {c['primary_container']};
            selection-color: {c['on_primary_container']};
            outline: none;
        }}
        QTabWidget::pane {{
            background-color: {c['surface']};
            border: none;
            padding-top: 8px;
        }}
        QTabBar::tab {{
            background-color: {c['surface_container_low']};
            color: {c['on_surface_variant']};
            border: 1px solid {c['outline_variant']};
            padding: 8px 16px;
            margin-right: 6px;
            border-radius: 8px;
            font-weight: 600;
            font-size: 12px;
        }}
        QTabBar::tab:hover {{
            background-color: {c['surface_container_high']};
            color: {c['on_surface']};
        }}
        QTabBar::tab:selected {{
            background-color: {c['primary_container']};
            color: {c['on_primary_container']};
            border-color: {c['primary']};
        }}
        QScrollArea {{
            border: none;
            background: transparent;
        }}
        QScrollBar:vertical {{
            background: transparent;
            width: 6px;
            margin: 2px 0;
        }}
        QScrollBar::handle:vertical {{
            background: {c['outline_variant']};
            border-radius: 3px;
            min-height: 24px;
        }}
        QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
            height: 0px;
        }}
    """


md3_base_stylesheet = studio_base_stylesheet
