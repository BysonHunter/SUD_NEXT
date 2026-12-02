"""Clinical Light/Dark palette for the native Qt shell and existing dialogs."""


def clinical_stylesheet(dark: bool) -> str:
    if dark:
        bg, panel, field, line = '#101b28', '#172635', '#203344', '#354b5d'
        text, muted, accent, soft, primary = '#e5edf5', '#a9bdcd', '#54ddce', '#23463f', '#082821'
    else:
        bg, panel, field, line = '#edf3f9', '#ffffff', '#f2f7fa', '#cbdbe5'
        text, muted, accent, soft, primary = '#142b46', '#50677d', '#007e78', '#d9f3f0', '#ffffff'
    return f'''
QMainWindow,QDialog,QStatusBar,QToolBar,QScrollArea,QScrollArea>QWidget>QWidget {{background:{bg};color:{text};}}
QLabel,QGroupBox,QCheckBox {{color:{text};}}
QToolBar {{background:{panel};border:0;border-bottom:1px solid {line};spacing:5px;padding:5px;}}
QToolButton,QPushButton {{background:{panel};color:{text};border:1px solid {line};border-radius:8px;padding:8px;}}
QToolButton:hover,QPushButton:hover {{background:{soft};border-color:{accent};}}
QPushButton:default {{background:{accent};color:{primary};border-color:{accent};font-weight:600;}}
QToolButton:disabled,QPushButton:disabled {{color:{muted};}}
QLineEdit,QSpinBox,QDoubleSpinBox,QComboBox {{background:{field};color:{text};border:1px solid {line};border-radius:7px;padding:7px;selection-background-color:{soft};selection-color:{text};}}
QLineEdit:focus,QSpinBox:focus,QDoubleSpinBox:focus,QComboBox:focus {{border-color:{accent};}}
QComboBox QAbstractItemView {{background:{panel};color:{text};selection-background-color:{soft};selection-color:{text};}}
QGroupBox {{background:{panel};border:1px solid {line};border-radius:12px;margin-top:18px;padding:12px;padding-top:20px;}}
QGroupBox::title {{subcontrol-origin:margin;left:12px;padding:0 6px;}}
QTableWidget {{background:{panel};alternate-background-color:{field};color:{text};gridline-color:{line};border:1px solid {line};border-radius:8px;selection-background-color:{soft};selection-color:{text};}}
QHeaderView::section {{background:{field};color:{text};border:0;border-bottom:1px solid {line};padding:8px;font-weight:600;}}
QScrollArea {{border:0;}}
'''
