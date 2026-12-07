"""
Deep Midnight Slate design tokens and shared QSS helpers for Sonopipe.
Smooth rounded geometry, crisp 1px hairline borders, HiDPI-ready typography.
"""

from __future__ import annotations

STUDIO = {
    # Surfaces
    "surface": "#0D1017",
    "surface_dim": "#090B10",
    "surface_container_low": "#121620",
    "surface_container": "#161B26",
    "surface_container_high": "#1E2433",
    "surface_container_highest": "#272F42",

    # Content
    "on_surface": "#F1F5F9",
    "on_surface_variant": "#A3B1C6",
    "muted": "#64748B",

    # Borders (soft hairline alpha)
    "outline": "rgba(255, 255, 255, 0.16)",
    "outline_variant": "rgba(255, 255, 255, 0.08)",

    # Primary accent (Electric Sky)
    "primary": "#38BDF8",
    "on_primary": "#062030",
    "primary_container": "#0C4A6E",
    "on_primary_container": "#E0F2FE",

    # Secondary
    "secondary": "#94A3B8",
    "secondary_container": "#1E293B",
    "on_secondary_container": "#F1F5F9",

    # Semantic / Status
    "success": "#10B981",
    "success_container": "#064E3B",
    "on_success_container": "#A7F3D0",

    "warning": "#F59E0B",
    "error": "#EF4444",
    "error_container": "#7F1D1D",
    "on_error_container": "#FECACA",

    # Typography
    "font_sans": '"Noto Sans", "Segoe UI", sans-serif',
    "font_mono": '"JetBrains Mono", "Roboto Mono", "Fira Code", monospace',
}

# Backwards-compatible alias for existing dialog imports
MD3 = STUDIO


def studio_base_stylesheet() -> str:
    """Shared rounded Midnight Slate stylesheet for windows and dialogs."""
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
            border-radius: 12px;
            padding: 8px 12px;
            font-size: 13px;
            selection-background-color: {c['primary_container']};
            selection-color: {c['on_primary_container']};
        }}
        QLineEdit:focus, QSpinBox:focus, QComboBox:focus {{
            border: 1px solid {c['primary']};
        }}
        QComboBox::drop-down {{
            border: none;
            width: 26px;
        }}
        QComboBox QAbstractItemView {{
            background-color: {c['surface_container_high']};
            color: {c['on_surface']};
            border: 1px solid {c['outline']};
            border-radius: 12px;
            padding: 6px;
            selection-background-color: {c['primary_container']};
            selection-color: {c['on_primary_container']};
            outline: none;
        }}
        QTabWidget::pane {{
            background-color: {c['surface']};
            border: none;
            padding-top: 10px;
        }}
        QTabBar::tab {{
            background-color: {c['surface_container_low']};
            color: {c['on_surface_variant']};
            border: 1px solid {c['outline_variant']};
            padding: 9px 18px;
            margin-right: 8px;
            border-radius: 12px;
            font-weight: 600;
            font-size: 13px;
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
            margin: 4px 0;
        }}
        QScrollBar::handle:vertical {{
            background: {c['outline']};
            border-radius: 3px;
            min-height: 24px;
        }}
        QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
            height: 0px;
        }}
    """


md3_base_stylesheet = studio_base_stylesheet
