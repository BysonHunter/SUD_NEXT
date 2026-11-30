"""Explicit series selection before copying files when Native is absent."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QDialog,QVBoxLayout,QLabel,QTableWidget,QTableWidgetItem,
    QAbstractItemView,QHeaderView,QDialogButtonBox)


class SeriesDialog(QDialog):
    def __init__(self,candidates,parent=None,dark=True):
        super().__init__(parent);self.setWindowTitle('Серия Native не найдена')
        self.candidates=candidates;layout=QVBoxLayout(self)
        screen=self.screen().availableGeometry()
        self.resize(min(1080,screen.width()-40),min(560,screen.height()-60))
        label=QLabel('В исследовании нет подходящей серии Native.\n'
                     'Выберите серию КТ для обработки. Будут скопированы только файлы выбранной серии.')
        label.setWordWrap(True);layout.addWidget(label)
        self.table=QTableWidget(len(candidates),6);self.table.setObjectName('dicom_series')
        self.table.setHorizontalHeaderLabels(['Серия','Описание','Снимков','Пациент','Дата','Доступность'])
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.verticalHeader().hide();self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.table.horizontalHeader().setSectionResizeMode(1,QHeaderView.Stretch)
        for row,candidate in enumerate(candidates):
            values=[candidate.get('status',{}).get('series_number',''),candidate['description'] or 'Без описания',
                    str(candidate['slices']),candidate['patient_id'],candidate['date'],
                    'Можно обработать' if candidate['eligible'] else candidate.get('disabled_reason','Не поддерживается')]
            for column,value in enumerate(values):
                item=QTableWidgetItem(value);item.setToolTip(value)
                if not candidate['eligible']:item.setFlags(item.flags() & ~Qt.ItemIsEnabled & ~Qt.ItemIsSelectable)
                self.table.setItem(row,column,item)
        layout.addWidget(self.table)
        self.buttons=QDialogButtonBox(QDialogButtonBox.Open|QDialogButtonBox.Cancel)
        self.buttons.button(QDialogButtonBox.Open).setText('Обработать выбранную серию')
        self.buttons.button(QDialogButtonBox.Cancel).setText('Отмена')
        self.buttons.button(QDialogButtonBox.Open).setEnabled(False)
        self.buttons.accepted.connect(self.accept);self.buttons.rejected.connect(self.reject)
        self.table.itemSelectionChanged.connect(lambda:self.buttons.button(QDialogButtonBox.Open).setEnabled(bool(self.selected_code())))
        self.table.cellDoubleClicked.connect(lambda *_:self.accept() if self.selected_code() else None)
        layout.addWidget(self.buttons)
        if dark:
            self.setStyleSheet('QDialog,QLabel{background:#101e2b;color:#e1ecf5}'
                'QTableWidget{background:#152b3b;color:#e1ecf5;gridline-color:#35536b;selection-background-color:#166379}'
                'QHeaderView::section{background:#214052;color:#e1ecf5;padding:8px}'
                'QPushButton{padding:8px;background:#214052;color:#e1ecf5;border:1px solid #417086;border-radius:4px}'
                'QPushButton:disabled{color:#718597}')

    def selected_code(self):
        row=self.table.currentRow()
        return self.candidates[row]['code'] if row>=0 and self.candidates[row]['eligible'] else None
