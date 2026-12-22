# v0.8 設計案: 図形・文字・画像の書き込み／書き出しをホームへ

作成日: 2026-12-22 ／ 状態: **実装済み（未公開）**。KJ の承認後に Sonnet で実装した。設計との違い: `render_text` はページ幅 `page_w_pt` も受け取る。図形の設定はビューアの 2 行目に出す（1 行目では「≫」の中に隠れるため）
前提: [PLAN.md](PLAN.md) の絶対条件（core は PySide6 を import しない、原本を上書きしない、重い処理は別スレッド）を守る。

## 1. 要望

1. 書き込みで、パワーポイントのように簡単な図形・文字・画像を置けるようにする。枠線と図形の背景色も設定できる。
2. リボンの「書き出し」タブの 3 つ（画像書き出し・圧縮・バッチ）を「ホーム」へ移す。

## 2. 使い方（完成の形）

リボン「書き足し」タブに「挿入」グループを足す。押すとビューアに切り替わり、ページの上に置ける。

```
書き足し │ [文字] [図形▼] [画像…] │ ページ番号 透かし ラベル 面付け │ 墨消し 書き込み │ …
                   └ 四角・角丸四角・楕円・三角・直線・矢印
ビューア上の行（図形を選んでいる間だけ）
         枠線 [なし●●●●＋] 太さ─○─ │ 塗り [なし●●●●＋] │ 文字 [色] [14▲▼]pt [左|中|右]
```

- **置く**: 図形はドラッグで大きさを決める（クリックだけなら標準の大きさ）。置いたら閲覧に戻り、置いた物が選ばれた状態になる。
- **直す**: 閲覧ツールのままクリックで選択、ドラッグで移動、四隅と辺の 8 点で拡大縮小（直線・矢印は両端の 2 点）。
  矢印キーで微調整、Delete で削除、Ctrl+C / Ctrl+V で複製、右クリックで最前面・最背面・削除。
- **文字**: 「文字」は枠線も塗りも無い四角として置き、すぐ入力に入る。四角・角丸・楕円・三角もダブルクリックで中に文字を書ける。
  枠の幅で自動改行し、入力の外をクリックか Esc で確定する。文字の無い「文字」枠は確定時に消す。
- **画像**: ファイルから選ぶか、ビューアで Ctrl+V。縦横比は保つ（Shift で自由変形）。枠線を付けられる。
- **図形の比率**: Shift を押しながらで正方形・正円、直線は 45° 刻み。
- **元に戻す**: Ctrl+Z / Ctrl+Y の既存の 1 本の履歴に入る。1 回のドラッグ・1 回の入力が 1 手。
- **保存**: 「保存」(Ctrl+S) に書き込みも必ず含める。いまはペンの線が Ctrl+S では入らず、「書き込みを含める」からしか保存できない。
  図形を置いて保存したのに消えている、という事故を防ぐため変える。

### 今回は作らないもの
図形の回転、影・グラデーション・半透明、複数選択とグループ化、書体の選択。
ページを回転・トリミングすると、そのページの書き込みが外れる既存の制限も残る（ペンと同じ）。

## 3. 方式の比較

| 方式 | 良い点 | 難点 |
|---|---|---|
| **A. ペンと同じレイヤーに置き、保存時に焼き込む（採用案）** | 履歴・タブ切替・保存の仕組みをそのまま使える。どのソフトでも印刷でも同じ見た目 | 保存した PDF を開き直すと、図形は動かせない（Relier で開いている間は何度でも直せる） |
| B. PDF の注釈として保存 | 保存後も Acrobat 等で動かせる | 表示と印刷がソフトごとに変わる。日本語文字の埋め込みが要る。圧縮で消えることがある |
| C. 右パネルの設定で位置を数値指定 | 実装が軽い | パワーポイントの操作感にならず、要望に合わない |

## 4. 作り

### 4.1 `core/shapes.py`（新規、GUI 非依存）

```python
RECT, ROUND, ELLIPSE, TRIANGLE, LINE, ARROW, IMAGE
@dataclass(frozen=True)
class ImageBlob:  key: str (sha1); data: bytes; width: int; height: int; jpeg: bool
@dataclass(frozen=True)
class Shape:
    kind: str
    box: tuple[float, float, float, float]      # x0, y0, x1, y1。ページに対する割合。LINE/ARROW は始点→終点
    line: Color | None; line_width: float       # 太さはページ幅に対する割合（Stroke と同じ）
    fill: Color | None
    text: str = ""; text_color: Color; text_size: float   # 文字の大きさもページ幅に対する割合
    align: str = "center"; valign: str = "middle"         # 「文字」は left / top
    image: ImageBlob | None = None
Mark = Stroke | Shape

load_image_blob(path | PIL.Image) -> ImageBlob      # EXIF の向きを反映、長辺 3000px に縮小。JPEG は q90、他は PNG
render_text(shape, box_w_pt, box_h_pt, px_per_pt) -> PIL.Image      # 透明 RGBA。画面と PDF の両方がこれを使う
hit_test(shape, x, y, aspect, tol) -> bool     # 塗りも文字も無い図形は線の近くだけ当たり
draw_marks(writer, page, marks) -> None        # 置いた順に重ねる。連続する Stroke は draw_strokes へ
```

- 図形・線・矢印はベクターで描く。画像は JPEG なら DCTDecode のまま、透過があれば SMask 付き。同じ `key` の画像は writer 内で 1 つを共有。
- 文字は `stamp.py` と同じく Pillow の画像（約 288dpi、`_find_font_file` を共用）。画面でも同じ画像を出すので、改行位置が保存後とずれない。
  代わりに、書き込んだ文字は検索・コピーできない。
- `pageops.py` は `draw_strokes` の呼び出し 2 か所を `draw_marks` に替え、`inks` の型を `Sequence[Mark]` に広げる。引数名は変えない。

### 4.2 `ui/shape_tools.py`（新規）と `ui/viewer.py`

- 書き込みレイヤー `_strokes[ref]` に Shape も混ぜて入れる。重なり順・タブの退避・保存がそのまま効く。
- 履歴に `("set", ref, before, after)` を足す（ページの列を丸ごと差し替える。図形の追加・移動・色変更・削除・順序はすべてこれ）。
- 選択・ハンドル・ドラッグ中の仮表示は `ShapeController`（`ui/shape_tools.py`）に置き、`_PageView` はマウスイベントを渡すだけにする。
- 閲覧ツールで図形の上を押したら選択・移動、図形以外は今までどおり（拡大中の移動・ダブルクリック拡大）。
- 入力は `_PageView` の上に重ねた `QPlainTextEdit`。文字サイズの pt は、通常版画像の幅 × 72 / 150 をページ幅(pt)として換算する。
- 図形の設定は `InkToolBar` と同じ `OverflowBar` に並べ、図形ツール中か選択中だけ出す。最後に使った色・太さは次の図形に引き継ぐ。
- 消しゴムは Stroke だけを消す（`_erase_at` で Shape を飛ばす）。「ページ消去」は図形も消す。

**壊しやすい点**: `Delete`・`Ctrl+Left/Right`・`Ctrl+A` はウィンドウ全体のショートカットで、Delete は**ページ削除**。
図形の選択中・入力中は `ShortcutOverride` を受けて奪い、ページが消えないことをテストで固定する。

### 4.3 保存まわり

- `MainWindow.save_dialog` は、今のページに載っている書き込みを `inks` として `write_pages` に渡し、成功後は `FinishPanel._on_saved` と同じ判定で `mark_ink_saved()`。
- 書き込みがあるときだけ、保存後のステータスに「書き込みを焼き込みました」と出す。
- `FinishPanel` の文言を「書き込み（ペン・図形・文字・画像）」に、数え方を「N 個」に改める。

### 4.4 リボン

- `DEFAULT_LAYOUT`: 「書き出し」タブを廃止し、「ホーム」の末尾に「書き出し」グループ `panel_export, panel_compress, panel_batch` を置く。
  「書き足し」の先頭に「挿入」グループ `ins_text, ins_shape, ins_image` を置く。`ins_shape` は QMenu 付き（`InstantPopup`）。
- **並びを編集済みの場合**: 初回起動時に 1 回だけ、保存済みの並びにも同じ移動を行う（設定 `ribbon_layout_rev` = 3 で管理）。
  「書き出し」に自分で足したボタンがあれば、そのタブは残す。`マイタブ` は触らない。
- 「ホーム」は横に長くなる。リボンの `minimumSizeHint` が 1280px を超えたら「先頭へ移動／末尾へ移動」を「先頭へ／末尾へ」に縮める。

## 5. 進め方

- **P0（Opus）** この設計を確定する。

> ### ── ここでモデルを切り替える: Opus → Sonnet ──
> KJ の承認後、P1 以降は Sonnet で実装する。§4 の公開インタフェースは変えない。迷ったら止めて Opus に戻す。

- **P1** リボンの移動と、編集済みの並びの引き継ぎ。`test_ribbon.py` を新しいタブ構成に直す。
- **P2** `core/shapes.py` と `draw_marks`、`pageops` の差し替え。各図形・塗り・枠なし・画像（透過／JPEG）・文字を PDF にして描画し、画素で確かめる。
- **P3** ビューアで図形を置く・選ぶ・動かす・大きさを変える・消す、履歴、設定の行。Delete でページが消えないテスト。
- **P4** 文字の入力、画像の挿入と貼り付け。
- **P5** Ctrl+S への統合、文言、`docs/API.md` と `README.md`、画面の撮影で確認、全テスト。

公開（リリース）は KJ の指示があるまでしない。
