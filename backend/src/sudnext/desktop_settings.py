"""Native settings matching the useful controls of the SUD_YOLO26 dialog."""
from PySide6.QtWidgets import (QDialog,QVBoxLayout,QFormLayout,QHBoxLayout,QLabel,
    QLineEdit,QPushButton,QFileDialog,QComboBox,QSpinBox,QDoubleSpinBox,QCheckBox,QDialogButtonBox,QMessageBox,
    QGroupBox,QGridLayout,QScrollArea,QWidget)
from .preferences import Preferences


class SettingsDialog(QDialog):
    def __init__(self,value,save,parent=None,can_edit_detection=False):
        super().__init__(parent);self.value=value;self.save=save;self.fields={}
        self.can_edit_detection=can_edit_detection;self.detection_fields={}
        self.setWindowTitle('Настройки SUD Next / Settings')
        available=self.screen().availableGeometry()
        self.setMinimumWidth(min(900,available.width()-40))
        if value.theme=='dark':
            self.setStyleSheet('QDialog,QScrollArea,QScrollArea>QWidget>QWidget{background:#101e2b;color:#e1ecf5}'
                'QLabel,QGroupBox,QCheckBox{color:#e1ecf5} QGroupBox{border:1px solid #35536b;border-radius:6px;margin-top:16px;padding-top:18px}'
                'QLineEdit,QSpinBox,QDoubleSpinBox,QComboBox{background:#1c3042;color:#e1ecf5;padding:5px;border:1px solid #35536b;border-radius:4px}'
                'QPushButton{padding:7px;background:#214052;color:#e1ecf5;border:1px solid #417086;border-radius:4px}')
        outer=QVBoxLayout(self);scroll=QScrollArea();scroll.setWidgetResizable(True)
        content=QWidget();layout=QVBoxLayout(content);scroll.setWidget(content);outer.addWidget(scroll)
        self.resize(min(980,available.width()-40),min(850 if can_edit_detection else 670,available.height()-60));form=QFormLayout()
        en=value.language=='en'
        def tr(ru,english):return english if en else ru
        self.language=QComboBox();self.language.addItem('Русский','ru');self.language.addItem('English','en')
        self.language.setCurrentIndex(self.language.findData(value.language))
        form.addRow(tr('Язык настольных меню','Desktop menu language'),self.language)
        self.theme=QComboBox();self.theme.addItem(tr('Тёмная','Dark'),'dark');self.theme.addItem(tr('Светлая','Light'),'light')
        self.theme.setCurrentIndex(self.theme.findData(value.theme));form.addRow(tr('Тема','Theme'),self.theme)
        for key,label in (('dicom_input',tr('Входная папка DICOM','Default DICOM folder')),
                          ('output_folder',tr('Папка экспорта результатов','Export folder')),
                          ('model_path',tr('Веса YOLO26 (.pt)','YOLO26 weights (.pt)'))):
            edit=QLineEdit(getattr(value,key));edit.setObjectName(key);self.fields[key]=edit
            row=QHBoxLayout();row.addWidget(edit);button=QPushButton('…');row.addWidget(button)
            button.clicked.connect(lambda _,k=key:self.browse(k));form.addRow(label,row)
        self.count=QSpinBox();self.count.setRange(1,100000);self.count.setValue(value.image_count);self.count.setObjectName('image_count')
        form.addRow(tr('Корональных изображений','Coronal image count'),self.count)
        self.format=QComboBox();self.format.addItems(['png','jpg']);self.format.setCurrentText(value.image_format)
        form.addRow(tr('Формат экспорта изображений','Image export format'),self.format)
        self.device=QComboBox();self.device.setEditable(True);self.device.addItems(['cpu','cuda:0']);self.device.setCurrentText(value.device)
        form.addRow(tr('Устройство детектора','Detector device'),self.device)
        self.native=QCheckBox(tr('Сначала Native; при отсутствии — выбор серии','Prefer Native; otherwise ask for a series'))
        self.native.setChecked(value.native_only);self.native.setObjectName('native_only');form.addRow(self.native)
        layout.addLayout(form)
        if can_edit_detection:
            group=QGroupBox(tr('Детекция · только admin','Detection · admin only'));group.setObjectName('detection_settings')
            grid=QGridLayout(group)
            def number(key,value):
                box=QDoubleSpinBox();box.setRange(0,1);box.setDecimals(8);box.setSingleStep(.000001)
                box.setValue(value);box.setObjectName(key);box.setMinimumWidth(135)
                self.detection_fields[key]=box;return box
            names=['Левая почка','Камень','Правая почка','Левая почка: пиелоэктазия',
                   'Правая почка: пиелоэктазия','Коралловидный камень']
            from .inference import CLASSES
            for i,name in enumerate(names):
                grid.addWidget(QLabel(CLASSES[i] if en else name),i,0,1,2)
                grid.addWidget(number('confidence_'+str(i),value.detection.confidence[str(i)]),i,2)
            for column,key in enumerate(('x_min','x_max','z_min','z_max'),1):grid.addWidget(QLabel(key.upper()),6,column)
            for row,side in enumerate(('right','left'),7):
                grid.addWidget(QLabel(tr('Правая почка' if side=='right' else 'Левая почка',side.title()+' kidney')),row,0)
                for column,key in enumerate(('x_min','x_max','z_min','z_max'),1):
                    grid.addWidget(number(side+'_'+key,getattr(getattr(value.detection,side),key)),row,column)
            hint=QLabel(tr('Координаты 0–1: X слева направо; Z снизу вверх (Z = 1 − Y метки YOLO).\n'
                          'Проверяется центр объекта. Камень допускается в любой из двух областей.\n'
                          'Шаг изменения 0,000001. Сохраняются 8 знаков после запятой.',
                          'Coordinates 0–1: X left to right; Z bottom to top (Z = 1 − YOLO Y).\n'
                          'Object centers are checked; stones may be in either region.\n'
                          'Step: 0.000001; eight decimal places are preserved.'))
            hint.setWordWrap(True);grid.addWidget(hint,9,0,1,5);layout.addWidget(group)
        if not can_edit_detection:
            access=QLabel(tr('Настройки детекции доступны после входа через «Войти как admin» в верхней панели. '
                            'Требуются логин admin и права администратора.',
                            'Detection settings require “Sign in as admin” in the top toolbar, '
                            'with the admin username and administrator privileges.'))
            access.setWordWrap(True);access.setObjectName('detection_access_hint');layout.addWidget(access)
        note=QLabel(tr('DICOMDIR читается первым. Если Native нет, программа предлагает выбрать серию КТ.\n'
            'Настройки вычислений применяются к новым исследованиям.\n'
            'Папка экспорта используется для PDF и выгрузки изображений (кнопка «Экспорт»).\n'
            'Рабочие HU-объёмы остаются в изолированном хранилище. Внутренние изображения — PNG.',
            'DICOMDIR is read first. If Native is absent, choose another CT series explicitly.\n'
            'Analysis settings apply to new studies.\n'
            'The export folder is used for PDF and image downloads (Export).\n'
            'HU volumes remain in isolated storage. Internal images remain PNG.'))
        note.setWordWrap(True);layout.addWidget(note);layout.addStretch()
        buttons=QDialogButtonBox(QDialogButtonBox.Save|QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Save).setText(tr('Сохранить','Save'))
        buttons.button(QDialogButtonBox.Cancel).setText(tr('Отмена','Cancel'))
        buttons.accepted.connect(self.commit);buttons.rejected.connect(self.reject);outer.addWidget(buttons)

    def browse(self,key):
        current=self.fields[key].text()
        if key=='model_path':path,_=QFileDialog.getOpenFileName(self,'YOLO26',current,'YOLO26 (*.pt)')
        else:path=QFileDialog.getExistingDirectory(self,'DICOM / Export',current)
        if path:self.fields[key].setText(path)

    def commit(self):
        try:
            payload=self.value.model_dump()
            payload.update({key:edit.text().strip() for key,edit in self.fields.items()})
            payload.update(language=self.language.currentData(),theme=self.theme.currentData(),image_count=self.count.value(),
                           image_format=self.format.currentText(),native_only=self.native.isChecked(),device=self.device.currentText())
            if self.can_edit_detection:
                payload['detection']={'confidence':{str(i):self.detection_fields['confidence_'+str(i)].value() for i in range(6)},
                    **{side:{key:self.detection_fields[side+'_'+key].value() for key in ('x_min','x_max','z_min','z_max')}
                       for side in ('right','left')}}
            self.value=Preferences.model_validate(self.save(Preferences.model_validate(payload)))
            self.accept()
        except Exception as exc:QMessageBox.warning(self,'Настройки / Settings',str(exc))
