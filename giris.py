# Giriş penceresi: önce atto / bfdr, sonra Gerçek / Simülasyon sorulur.
# Seçilen program ayrı bir işlem olarak açılır (gui.py hiç değişmeden); o kapanınca giriş penceresi geri gelir.
# Kullanım: BASLAT.bat (ya da python giris.py)
import os
import sys

from PySide6 import QtCore, QtWidgets
from PySide6.QtCore import Qt

from bfdr import HERE, app_kur

PROGRAMS = {"atto": "gui.py", "bfdr": "bfdr.py"}


class Giris(QtWidgets.QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("GTU Lab Otomasyon")
        self.resize(560, 320)
        self.choice = None
        self.process = QtCore.QProcess(self)
        self.process.setWorkingDirectory(HERE)
        self.process.finished.connect(self.program_closed)
        self.process.errorOccurred.connect(self.program_failed)

        v = QtWidgets.QVBoxLayout(self)
        v.setContentsMargins(32, 24, 32, 24)
        self.question = QtWidgets.QLabel(alignment=Qt.AlignCenter)
        self.question.setStyleSheet("font-size:20px;")
        v.addWidget(self.question)
        v.addSpacing(12)
        row = QtWidgets.QHBoxLayout()
        self.left = QtWidgets.QPushButton()
        self.right = QtWidgets.QPushButton()
        self.left.clicked.connect(lambda: self.pick(0))
        self.right.clicked.connect(lambda: self.pick(1))
        row.addWidget(self.left)
        row.addWidget(self.right)
        v.addLayout(row)
        v.addSpacing(8)
        self.back = QtWidgets.QPushButton("Geri")
        self.back.setStyleSheet("padding:6px 16px; font-size:14px; font-weight:normal;")
        self.back.clicked.connect(self.step_one)
        v.addWidget(self.back, 0, Qt.AlignLeft)
        self.step_one()

    def step_one(self):
        self.choice = None
        self.question.setText("Hangisine giriyorsunuz?")
        self.left.setText("atto")
        self.right.setText("bfdr")
        self.back.hide()

    def step_two(self):
        self.question.setText(f"{self.choice}: gerçek cihaz mı, simülasyon mu?")
        self.left.setText("Gerçek")
        self.right.setText("Simülasyon")
        self.back.show()

    def pick(self, index):
        if self.choice is None:
            self.choice = ("atto", "bfdr")[index]
            self.step_two()
            return
        args = [os.path.join(HERE, PROGRAMS[self.choice])] + (["--sim"] if index == 1 else [])
        self.process.start(sys.executable, args)      # sys.executable: BASLAT.bat'ın bulduğu Python (pythonw)
        self.hide()

    def program_closed(self):
        self.step_one()
        self.show()
        self.raise_()
        self.activateWindow()

    def program_failed(self, error):
        if error == QtCore.QProcess.FailedToStart:     # çalışırken çökme 'finished' ile de gelir; orada geri döneriz
            QtWidgets.QMessageBox.warning(self, "Açılamadı", f"{PROGRAMS[self.choice]} başlatılamadı.")
            self.program_closed()


def main():
    app = app_kur()
    window = Giris()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
