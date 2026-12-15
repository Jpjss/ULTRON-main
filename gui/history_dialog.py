import sqlite3

from PyQt6.QtWidgets import (
    QDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget, QMessageBox,
    QPlainTextEdit, QPushButton, QVBoxLayout,
)

from gui.style import hud_font
from gui.theme import C
from memory import history


class HistoryDialog(QDialog):
    PAGE = 30

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Histórico de conversas")
        self.resize(680, 500)
        self.setFont(hud_font(9))
        self.setStyleSheet(f"""
            QDialog {{ background: {C.BG}; }}
            QWidget {{ color: {C.TEXT}; }}
            QLineEdit, QListWidget, QPlainTextEdit, QPushButton {{
                background: {C.BG}; border: 1px solid {C.BORDER_B}; padding: 6px;
            }}
            QListWidget::item:selected {{ background: {C.PRI}; color: {C.BG}; }}
            QPushButton:disabled {{ color: {C.TEXT_DIM}; }}
            QPushButton:hover {{ border-color: {C.PRI}; }}
        """)
        layout = QVBoxLayout(self)
        filters = QHBoxLayout()
        layout.addLayout(filters)
        self.query = QLineEdit()
        self.query.setPlaceholderText("Pesquisar por assunto ou nome")
        self.day = QLineEdit()
        self.day.setPlaceholderText("AAAA-MM-DD")
        self.day.setMaximumWidth(145)
        filters.addWidget(self.query)
        filters.addWidget(self.day)
        self.listing = QListWidget()
        layout.addWidget(self.listing, 2)
        self.detail = QPlainTextEdit()
        self.detail.setReadOnly(True)
        layout.addWidget(self.detail, 1)
        controls = QHBoxLayout()
        layout.addLayout(controls)
        self.back = QPushButton("Mais recentes")
        self.next_page = QPushButton("Mais antigas")
        self.status = QLabel()
        self.remove = QPushButton("Excluir mensagem")
        for widget in (self.back, self.next_page, self.status, self.remove):
            controls.addWidget(widget)
        self.back.clicked.connect(lambda: self.load(self.offset - self.PAGE))
        self.next_page.clicked.connect(lambda: self.load(self.offset + self.PAGE))
        self.remove.clicked.connect(self.delete_selected)
        self.listing.currentRowChanged.connect(self.select)
        self.query.textChanged.connect(lambda: self.load(0))
        self.day.textChanged.connect(lambda: self.load(0))
        self.load(0)

    def load(self, offset):
        self.offset = max(0, offset)
        self.listing.clear()
        self.detail.clear()
        self.remove.setEnabled(False)
        self.back.setEnabled(self.offset > 0)
        self.next_page.setEnabled(False)
        try:
            rows = history.search(self.query.text(), self.day.text().strip(),
                                  self.PAGE + 1, self.offset)
        except sqlite3.Error:
            self.status.setText("Erro de leitura")
            return
        self.rows = rows[:self.PAGE]
        self.next_page.setEnabled(len(rows) > self.PAGE)
        self.status.setText(f"Página {1 + self.offset // self.PAGE}" if rows else "Sem resultados")
        for row in self.rows:
            author = "Você" if row["author"] == "User" else row["author"]
            stamp = row["stamp"].replace("T", " ")
            preview = " ".join(row["body"][:100].split())
            self.listing.addItem(f"{stamp}  ·  {author}  ·  {preview}")
        if rows:
            self.listing.setCurrentRow(0)

    def select(self, index):
        self.remove.setEnabled(index >= 0)
        self.detail.setPlainText(self.rows[index]["body"] if index >= 0 else "")

    def delete_selected(self):
        row = self.rows[self.listing.currentRow()]
        choice = QMessageBox.question(self, "Excluir mensagem",
                                      "Excluir a mensagem selecionada do histórico local?",
                                      defaultButton=QMessageBox.StandardButton.No)
        if choice == QMessageBox.StandardButton.Yes:
            try:
                history.delete(row)
            except sqlite3.Error:
                self.status.setText("Erro ao excluir")
                return
            self.load(self.offset if len(self.rows) > 1 else self.offset - self.PAGE)
