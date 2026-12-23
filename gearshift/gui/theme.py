ACCENT = "#00B4FF"
BG = "#0E0F11"
PANEL = "#17181B"
PANEL_2 = "#1E2024"
LINE = "#2A2D33"
TEXT = "#E8E9EB"
MUTED = "#8B9099"

QSS = f"""
* {{ font-family: "Inter", "Noto Sans", "DejaVu Sans", "Segoe UI", sans-serif; color: {TEXT}; }}
QMainWindow, QWidget#root {{ background: {BG}; }}
QWidget#topbar {{ background: {BG}; border-bottom: 1px solid {LINE}; }}
QWidget#rail {{ background: {PANEL}; border-right: 1px solid {LINE}; }}
QWidget#panel {{ background: {PANEL}; border-right: 1px solid {LINE}; }}
QLabel#h1 {{ font-size: 22px; font-weight: 700; letter-spacing: 2px; }}
QLabel#h2 {{ font-size: 12px; font-weight: 700; letter-spacing: 2px; color: {MUTED}; }}
QLabel#muted {{ color: {MUTED}; }}
QLabel#big {{ font-size: 44px; font-weight: 300; }}
QLabel#offline {{ background: #3A1D1D; color: #FFB4B4; padding: 8px; }}

QPushButton {{ background: {PANEL_2}; border: 1px solid {LINE}; border-radius: 3px;
               padding: 7px 14px; font-weight: 600; letter-spacing: 1px; }}
QPushButton:hover {{ border-color: {ACCENT}; }}
QPushButton:checked {{ background: {ACCENT}; color: #001018; border-color: {ACCENT}; }}
QPushButton#primary {{ background: {ACCENT}; color: #001018; border: none; }}
QPushButton#flat {{ background: transparent; border: none; text-align: left; padding: 9px 12px; font-weight: 500; letter-spacing: 0; }}
QPushButton#flat:hover {{ background: {PANEL_2}; color: {ACCENT}; }}
QPushButton#flat:checked {{ background: {PANEL_2}; color: {ACCENT}; }}
QPushButton#tab {{ background: transparent; border: none; border-bottom: 2px solid transparent;
                   border-radius: 0; padding: 8px 2px; color: {MUTED}; font-size: 10px; letter-spacing: 1px; }}
QPushButton#tab:checked {{ color: {TEXT}; border-bottom: 2px solid {ACCENT}; background: transparent; }}
QPushButton#railbtn {{ background: transparent; border: none; border-left: 3px solid transparent;
                       border-radius: 0; padding: 14px 0; }}
QPushButton#railbtn:hover {{ background: {PANEL_2}; }}
QPushButton#railbtn:checked {{ border-left: 3px solid {ACCENT}; background: {PANEL_2}; }}
QPushButton#profile {{ background: transparent; border: none; font-size: 14px; letter-spacing: 1.5px; }}
QPushButton#profile:hover {{ color: {ACCENT}; }}

QComboBox, QLineEdit, QSpinBox, QDoubleSpinBox {{ background: {PANEL_2}; border: 1px solid {LINE}; border-radius: 3px;
                                  padding: 6px 8px; selection-background-color: {ACCENT}; }}
QComboBox:focus, QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus {{ border-color: {ACCENT}; }}
QComboBox QAbstractItemView {{ background: {PANEL_2}; border: 1px solid {LINE}; selection-background-color: {ACCENT}; }}
QListWidget {{ background: transparent; border: none; outline: 0; }}
QListWidget::item {{ padding: 8px 10px; border-radius: 3px; }}
QListWidget::item:hover {{ background: {PANEL_2}; }}
QListWidget::item:selected {{ background: {PANEL_2}; color: {ACCENT}; }}
QSlider::groove:horizontal {{ height: 4px; background: {LINE}; border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: {ACCENT}; border-radius: 2px; }}
QSlider::handle:horizontal {{ background: {TEXT}; width: 14px; height: 14px; margin: -5px 0; border-radius: 7px; }}
QSlider::groove:vertical {{ width: 4px; background: {LINE}; border-radius: 2px; }}
QSlider::add-page:vertical {{ background: {LINE}; border-radius: 2px; }}
QSlider::handle:vertical {{ background: {TEXT}; width: 14px; height: 14px; margin: 0 -5px; border-radius: 7px; }}
QPushButton:disabled {{ color: {MUTED}; }}
QPushButton:checked:disabled {{ background: {LINE}; color: {MUTED}; border-color: {MUTED}; }}
QComboBox:disabled, QDoubleSpinBox:disabled, QSpinBox:disabled {{ color: {MUTED}; }}
QSlider::handle:disabled {{ background: {MUTED}; }}
QSlider::sub-page:horizontal:disabled {{ background: {LINE}; }}
QScrollArea {{ border: none; background: transparent; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}
QAbstractScrollArea {{ background: transparent; }}
QScrollBar:vertical, QScrollBar:horizontal {{ background: transparent; width: 8px; height: 8px; }}
QScrollBar::handle {{ background: {LINE}; border-radius: 4px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QDialog {{ background: {PANEL}; }}
QCheckBox::indicator {{ width: 16px; height: 16px; border: 1px solid {LINE}; border-radius: 3px; background: {PANEL_2}; }}
QCheckBox::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT}; }}
QToolTip {{ background: {PANEL_2}; color: {TEXT}; border: 1px solid {LINE}; }}
QSpinBox::up-button, QSpinBox::down-button, QDoubleSpinBox::up-button, QDoubleSpinBox::down-button {{ width: 0; border: none; }}
QComboBox::drop-down {{ border: none; width: 24px; }}
"""
