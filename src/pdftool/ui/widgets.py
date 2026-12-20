"""共通の小さな部品。"""

from __future__ import annotations

from PySide6.QtCore import QPoint, QSize, Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QDoubleSpinBox,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLayout,
    QLineEdit,
    QPushButton,
    QSlider,
    QToolButton,
    QVBoxLayout,
    QWidget,
)


class SliderSpin(QWidget):
    """スライダー + 数値欄。どちらを動かしても連動する（QDoubleSpinBox と同じ呼び方ができる）。"""

    valueChanged = Signal(float)
    SCALE = 10      # スライダーは 0.1 刻みの整数で持つ

    def __init__(self, minimum: float = 0.0, maximum: float = 50.0, value: float = 0.0,
                 suffix: str = " mm", parent: QWidget | None = None):
        super().__init__(parent)
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.spin = QDoubleSpinBox()
        self.spin.setDecimals(1)
        self.spin.setSingleStep(0.5)
        self.spin.setSuffix(suffix)
        self.spin.setFixedWidth(84)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(8)
        lay.addWidget(self.slider, 1)
        lay.addWidget(self.spin)
        self.setRange(minimum, maximum)
        self.setValue(value)
        self.slider.valueChanged.connect(self._from_slider)
        self.spin.valueChanged.connect(self._from_spin)

    def setRange(self, minimum: float, maximum: float) -> None:
        self.spin.setRange(minimum, maximum)
        self.slider.setRange(round(minimum * self.SCALE), round(maximum * self.SCALE))

    def setSuffix(self, suffix: str) -> None:
        self.spin.setSuffix(suffix)

    def value(self) -> float:
        return self.spin.value()

    def setValue(self, v: float) -> None:
        self.spin.setValue(v)      # → _from_spin がスライダーを追従させる

    def _from_slider(self, i: int) -> None:
        v = i / self.SCALE
        if abs(self.spin.value() - v) > 1e-9:
            self.spin.setValue(v)      # spin 側の valueChanged が signal を出す

    def _from_spin(self, v: float) -> None:
        i = round(v * self.SCALE)
        if self.slider.value() != i:
            self.slider.blockSignals(True)
            self.slider.setValue(i)
            self.slider.blockSignals(False)
        self.valueChanged.emit(v)


class OverflowBar(QWidget):
    """部品を横 1 行に並べる。入りきらない後ろの部品は、右端の「≫」を押すと出るポップアップに移す。

    QToolBar の「≫」は QMainWindow の外では隠れた部品を出せないので、自前で作っている。
    2 行・3 行に折り返さず、幅が足りなくても操作は必ずどこかから届く。
    add() で並べた順（左が先）に残り、足りないときは後ろの部品から「≫」の中へ移る。
    """

    SPACING = 6

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self._items: list[QWidget] = []
        self._wanted: dict[QWidget, bool] = {}          # False の部品は、幅に関係なく出さない
        self._lay = QHBoxLayout(self)
        self._lay.setContentsMargins(0, 0, 0, 0)
        self._lay.setSpacing(self.SPACING)
        self._lay.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)    # 幅の下限は minimumSizeHint で決める
        self._lay.addStretch(1)
        self.more_btn = QToolButton()
        self.more_btn.setText("≫")
        self.more_btn.setToolTip("入りきらない操作を表示します")
        self.more_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.more_btn.clicked.connect(self._open_popup)
        self.more_btn.hide()
        self._lay.addWidget(self.more_btn)
        self._popup = QFrame(self, Qt.WindowType.Popup)
        self._popup.setObjectName("overflowPopup")
        self._popup.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._pop_lay = QVBoxLayout(self._popup)           # 縦に並べる（横一列だと画面より広くなる）
        self._pop_lay.setContentsMargins(8, 8, 8, 8)
        self._pop_lay.setSpacing(6)
        self._relaying = False

    # -- 部品の追加 -----------------------------------------------------------
    def add(self, widget: QWidget) -> None:
        self._items.append(widget)
        self._wanted[widget] = True
        widget.setParent(self)
        self._relayout()

    def add_separator(self) -> QWidget:
        sep = QFrame()
        sep.setFixedSize(1, 20)
        sep.setStyleSheet("background: #e5e7eb; border: none;")
        sep.setProperty("separator", True)
        self.add(sep)
        return sep

    def set_wanted(self, widget: QWidget, on: bool) -> None:
        """widget を出す／出さない（ペンのときだけ色を出す、など）。出さない間は幅を取らない。"""
        if self._wanted.get(widget) != on:
            self._wanted[widget] = on
            self._relayout()

    def hidden_widgets(self) -> list[QWidget]:
        """幅が足りず「≫」の中に移っている部品（区切り線は除く）。"""
        return [w for w in self._items if self._wanted[w] and w.parent() is self._popup
                and not w.property("separator")]

    # -- 配置 -----------------------------------------------------------------
    def sizeHint(self) -> QSize:
        wants = [w for w in self._items if self._wanted[w]]
        w = sum(x.sizeHint().width() for x in wants) + self.SPACING * max(0, len(wants) - 1)
        return QSize(w, max((x.sizeHint().height() for x in wants), default=0))

    def minimumSizeHint(self) -> QSize:
        return QSize(self.more_btn.sizeHint().width(), self.sizeHint().height())

    def resizeEvent(self, e) -> None:
        super().resizeEvent(e)
        self._relayout()

    def _relayout(self) -> None:
        if self._relaying:
            return
        self._relaying = True
        try:
            wants = [w for w in self._items if self._wanted[w]]
            for w in self._items:
                self._lay.removeWidget(w)                  # 入れ直す前に外す（二重登録を避ける）
                self._pop_lay.removeWidget(w)
                if not self._wanted[w]:
                    w.hide()
            avail = self.width()
            sp = self.SPACING
            total = sum(w.sizeHint().width() for w in wants) + sp * max(0, len(wants) - 1)
            if total <= avail:
                shown = wants
            else:
                room = avail - self.more_btn.sizeHint().width() - sp
                shown, used = [], 0
                for w in wants:
                    need = w.sizeHint().width() + (sp if shown else 0)
                    if used + need > room:
                        break
                    shown.append(w)
                    used += need
            over = [w for w in wants if w not in shown]
            while shown and shown[-1].property("separator"):          # 区切り線で終わらせない
                over.insert(0, shown.pop())
            for w in shown:
                self._lay.insertWidget(self._lay.count() - 2, w)       # 順序どおりにバーへ（親もバーに戻る）
                w.setVisible(True)
            for w in over:
                if w.property("separator"):
                    w.hide()
                else:
                    self._pop_lay.addWidget(w, 0, Qt.AlignmentFlag.AlignLeft)   # 親がポップアップに変わる
                    w.setVisible(True)
            self.more_btn.setVisible(bool(self.hidden_widgets()))
        finally:
            self._relaying = False

    def _open_popup(self) -> None:
        if self._popup.isVisible():
            self._popup.hide()
            return
        self._popup.adjustSize()
        pos = self.more_btn.mapToGlobal(QPoint(self.more_btn.width() - self._popup.width(), self.more_btn.height() + 4))
        self._popup.move(max(self.window().x(), pos.x()), pos.y())
        self._popup.show()


class TargetPagesBox(QGroupBox):
    """「対象ページ」の選び方（全ページ／選択ページ／範囲指定）と、全選択・全解除のボタン。

    画像書き出しタブと同じ選び方をほかのタブでも使えるようにした部品。選んだページは
    サムネイル一覧の選択そのもの（`window.view.selected_rows()`）なので、各操作はそれを読めばよい。
      全ページ  = 何も選んでいない状態（操作は全ページに効く）
      選択ページ = サムネイルでクリックして選んだページ
      範囲指定  = 「1-5,8,10-12」の入力どおりにサムネイルを選ぶ
    """

    def __init__(self, window, parent: QWidget | None = None):
        super().__init__("対象ページ", parent)
        self.window_ = window
        self._applying = False
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 6, 8, 6)
        lay.setSpacing(4)
        self.combo = QComboBox()
        self.combo.addItem("全ページ", "all")
        self.combo.addItem("選択ページ", "selected")
        self.combo.addItem("範囲指定", "spec")
        lay.addWidget(self.combo)
        self.spec_edit = QLineEdit()
        self.spec_edit.setPlaceholderText("例: 1-5,8,10-12")
        self.spec_edit.setEnabled(False)
        lay.addWidget(self.spec_edit)
        row = QHBoxLayout()
        self.select_all_btn = QPushButton("全選択")
        self.select_none_btn = QPushButton("全解除")
        self.select_all_btn.setToolTip("すべてのページを選ぶ（Ctrl+A）")
        self.select_none_btn.setToolTip("選択をすべて外す（Ctrl+Shift+A）")
        row.addWidget(self.select_all_btn)
        row.addWidget(self.select_none_btn)
        lay.addLayout(row)
        self.label = QLabel()
        self.label.setWordWrap(True)
        self.label.setStyleSheet("color: #666;")
        lay.addWidget(self.label)

        self.combo.currentIndexChanged.connect(self._on_mode_changed)
        self.spec_edit.textChanged.connect(lambda _t: self._apply_spec())
        self.select_all_btn.clicked.connect(window.select_all)
        self.select_none_btn.clicked.connect(window.select_none)
        self.refresh()

    # -- 状態 -----------------------------------------------------------------
    @property
    def mode(self) -> str:
        return self.combo.currentData()

    def on_selection_changed(self, rows: list[int]) -> None:
        """サムネイルの選択が変わった。範囲指定の入力中でなければ「全ページ／選択ページ」を合わせる。"""
        if self._applying:
            return
        if self.mode != "spec":
            idx = self.combo.findData("selected" if rows else "all")
            if self.combo.currentIndex() != idx:
                self.combo.blockSignals(True)
                self.combo.setCurrentIndex(idx)
                self.combo.blockSignals(False)
        self.refresh(rows)

    def refresh(self, rows: list[int] | None = None) -> None:
        pl = self.window_.page_list
        has = pl is not None and len(pl) > 0
        if rows is None:
            rows = self.window_.view.selected_rows() if has else []
        self.select_all_btn.setEnabled(has)
        self.select_none_btn.setEnabled(has and bool(rows))
        self.label.setStyleSheet("color: #666;")
        if not has:
            self.label.setText("PDF を開くと使えます")
        elif rows:
            self.label.setText(f"対象: 選択中の {len(rows)} ページ（全 {len(pl)} ページ中）")
        else:
            self.label.setText(f"対象: 全 {len(pl)} ページ（未選択）")

    def describe(self) -> str:
        return self.label.text()

    # -- 操作 -----------------------------------------------------------------
    def _on_mode_changed(self, _i: int) -> None:
        mode = self.mode
        self.spec_edit.setEnabled(mode == "spec")
        if mode == "all":
            self.window_.select_none()
        elif mode == "spec":
            self._apply_spec()
        self.refresh()

    def _apply_spec(self) -> None:
        """範囲指定の入力どおりにサムネイルを選ぶ。入力が誤っていれば選択は変えず、理由を出す。"""
        pl = self.window_.page_list
        if self.mode != "spec" or not pl or not len(pl):
            return
        text = self.spec_edit.text().strip()
        if not text:
            return
        from pdftool.core.pageops import parse_page_spec

        try:
            rows = parse_page_spec(text, len(pl))
        except ValueError as e:
            self.label.setStyleSheet("color: #b00;")
            self.label.setText(str(e))
            return
        self._applying = True
        try:
            self.window_.view.select_rows(rows)
        finally:
            self._applying = False
        self.refresh(self.window_.view.selected_rows())
