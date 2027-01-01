# core / utils 公開インタフェース

Opus フェーズで確定させた関数シグネチャ。**Sonnet フェーズではここを変更しない。**
変更が必要になったら実装を止めて報告する。

型は Python の記法。`Path | str` は `pathlib.Path` を推奨。

---

## core/document.py — PDF の読み込み・レンダリング

```python
# 例外（すべて PdfError のサブクラス。.message は日本語、.path は対象ファイル）
class PdfError(Exception)            # 基底
class PdfNotFoundError(PdfError)     # ファイルが無い
class PdfEncryptedError(PdfError)    # パスワード付き（未指定 or 誤り）
class PdfBrokenError(PdfError)       # 破損・非PDF
class PdfEmptyError(PdfError)        # 0 ページ

@dataclass(frozen=True)
class PageInfo:
    index: int        # 0 始まり
    width_pt: float   # /Rotate 適用後の見た目の幅（pt）
    height_pt: float
    rotation: int     # PDF 内の /Rotate (0/90/180/270)

@dataclass(frozen=True)
class PdfInfo:
    path: Path
    page_count: int   # 暗号化で開けなかった場合は -1
    file_size: int
    encrypted: bool

class PdfDocument:
    path: Path
    page_count: int
    file_size: int
    def __init__(self, path: Path | str, password: str | None = None)
    def close(self) -> None                       # 冪等
    def __enter__ / __exit__                      # with で使う
    def page_info(self, index: int) -> PageInfo
    def all_page_info(self) -> list[PageInfo]
    def render_page(self, index: int, *, dpi: float = 150.0, rotation: int = 0) -> PIL.Image.Image
    def render_thumbnail(self, index: int, *, width: int = 180, rotation: int = 0) -> PIL.Image.Image

def open_document(path: Path | str, password: str | None = None) -> PdfDocument
def probe(path: Path | str) -> PdfInfo    # 暗号化は例外にせず encrypted=True で返す
```

- `rotation` は「追加で回す角度」。PDF 内の /Rotate は pdfium が自動適用済み
- `render_thumbnail` は回転後の横幅が `width` px になるスケールで描画する
- 戻り値の PIL Image は RGB。UI 側で `QImage` に変換する
- **スレッド**: pdfium 呼び出しはモジュール共通の RLock で直列化される。複数スレッドから呼んでも壊れないが並列にはならない

---

## core/compress.py — 圧縮（Ghostscript）

```python
@dataclass(frozen=True)
class CompressParams:
    dpi: int
    quality: int                 # JPEG 品質 1..100
    def describe(self) -> str    # '150dpi / 品質70'

QUALITY_LADDER: tuple[CompressParams, ...]   # 高品質→低品質。二分探索の対象
PRESETS: dict[str, CompressParams]           # 'high' / 'standard' / 'small'
DEFAULT_MAX_TRIALS = 6
MB = 1024 * 1024

class GhostscriptError(PdfError)
class GhostscriptNotFoundError(GhostscriptError)
class CompressCancelled(Exception)

@dataclass(frozen=True)
class CompressProgress:
    trial: int                   # 1 始まり
    max_trials: int
    params: CompressParams
    size_bytes: int | None       # None = 試行開始時
    message: str                 # そのまま表示できる日本語

@dataclass
class CompressResult:
    output_path: Path
    original_size: int
    output_size: int
    target_size: int | None      # プリセット圧縮では None
    achieved: bool
    trials: int
    params: CompressParams
    history: list[tuple[CompressParams, int]]
    ratio: float                 # property: output / original

ProgressCallback = Callable[[CompressProgress], None]
CancelCheck = Callable[[], bool]

def format_size(n: int) -> str   # '7.2 MB' / '830 KB' / '12 B'

def compress_to_target(
    src: Path | str, target_mb: float, *,
    out_dir: Path | None = None,          # None = 元と同じフォルダ
    max_trials: int = DEFAULT_MAX_TRIALS,
    ladder: tuple[CompressParams, ...] = QUALITY_LADDER,
    gs: Path | None = None,               # None = find_ghostscript()
    progress: ProgressCallback | None = None,
    cancel: CancelCheck | None = None,
) -> CompressResult

def compress_with_params(src, params: CompressParams, *, out_dir=None, gs=None, progress=None, cancel=None) -> CompressResult
def compress_preset(src, preset: str, **kw) -> CompressResult     # preset は PRESETS のキー

# 低レベル（通常は使わない）
def build_gs_command(gs: Path, src: Path, dst: Path, params: CompressParams) -> list[str]
def run_ghostscript(gs: Path, src: Path, dst: Path, params: CompressParams, cancel: CancelCheck | None = None) -> int
```

- 出力名は `utils.naming.output_file(src, "compressed", ".pdf")` → `yy-mm-dd_元名_compressed.pdf`
- 暗号化・破損 PDF は Ghostscript を呼ぶ前に `PdfError` で弾く
- `cancel()` が True を返すと Ghostscript を kill して `CompressCancelled`
- CLI: `python -m pdftool.core.compress 入力.pdf --target 5` / `--preset standard`

---

## core/pageops.py — ページ操作（結合・分割・削除・回転・並べ替え）

```python
@dataclass(frozen=True)
class PageRef:
    source_path: Path
    source_index: int            # 元 PDF 内の 0 始まり
    rotation: int = 0            # 追加の累積回転 0/90/180/270（自動で mod 360）
    def rotated(self, delta: int) -> PageRef

def parse_page_spec(spec: str, page_count: int) -> list[int]
        # '1-5,8,10-12'（1 始まり）→ 0 始まりインデックス列。不正は ValueError（日本語）

class PageList:                  # 編集セッション。全変更操作は Undo 可能
    def __init__(self, pages: Iterable[PageRef] = (), passwords: dict[Path, str] | None = None)
    @staticmethod
    def load_refs(path: Path | str, password: str | None = None) -> list[PageRef]
    @classmethod
    def from_pdf(cls, path: Path | str, password: str | None = None) -> PageList

    pages: tuple[PageRef, ...]   # property
    __len__, __getitem__
    sources: list[Path]          # property。含まれる元ファイル（出現順）
    is_modified: bool            # property。最後の save 以降に変更があるか
    can_undo / can_redo: bool
    def undo(self) -> bool
    def redo(self) -> bool

    # 変更操作（indices は 0 始まり。重複・順不同可）
    def append_pdf(self, path, password=None) -> int          # 結合。追加ページ数を返す
    def insert_pdf(self, path, at: int, password=None) -> int
    def remove(self, indices: Iterable[int]) -> None          # 全削除は ValueError
    def rotate(self, indices: Iterable[int], delta: int) -> None   # 90 の倍数、負も可
    def move(self, indices: Iterable[int], to: int) -> None   # 選択群を「元の位置 to の直前」へ（D&D 用）
    def reorder(self, new_order: Sequence[int]) -> None       # 完全な順列

    # 書き出し（すべて新規ファイル。既存名なら _2, _3 …）
    def default_output_path(self, suffix: str = "edited") -> Path
    def save(self, dest: Path | str | None = None) -> Path    # None → yy-mm-dd_先頭元名_edited.pdf
    def export_subset(self, indices, dest=None) -> Path       # 分割（選択ページを別ファイルへ）。状態は不変
    def export_split_all(self, out_dir=None) -> list[Path]    # 1 ページ 1 ファイル → yy-mm-dd_元名_split/元名_p001.pdf

def write_pages(pages: Sequence[PageRef], dest: Path | str, passwords: dict[Path, str] | None = None) -> Path
        # 元ファイルと同じパスは PdfError で拒否。.part に書いてから rename
def merge_pdfs(paths: Sequence[Path | str], dest: Path | str | None = None) -> Path
```

- 回転は保存時に pypdf の `page.rotate()` で /Rotate に加算する（元の /Rotate と累積）
- サムネイル表示側は `PdfDocument.render_thumbnail(ref.source_index, rotation=ref.rotation)` で回転をプレビューする

---

## utils/naming.py — 出力ファイル名規則

```python
def date_prefix(today: date | None = None) -> str                   # '26-09-12'
def unique_path(path: Path) -> Path                                  # 存在すれば _2, _3 …
def output_file(source: Path, suffix: str, ext: str | None = None,
                out_dir: Path | None = None, today: date | None = None) -> Path
        # → {out_dir or source.parent}/yy-mm-dd_{source.stem}_{suffix}{ext}
def output_dir(source: Path, suffix: str, out_dir: Path | None = None, today: date | None = None) -> Path
        # → {out_dir or source.parent}/yy-mm-dd_{source.stem}_{suffix}/   （mkdir はしない）
def numbered_name(source: Path, index: int, ext: str, width: int = 3) -> str
        # → '{source.stem}_p001.png'   index は 1 始まり
```

---

## utils/gs_locator.py — Ghostscript 検出

```python
def find_ghostscript() -> Path | None       # lru_cache。環境変数 PDFTOOL_GS → PATH → Program Files\gs\gs*\bin
def ghostscript_version(gs_path: Path) -> str | None
```

---

## core/export.py — 画像書き出し（Phase 5 で実装済み）

```python
class ExportCancelled(Exception)

@dataclass(frozen=True)
class ExportOptions:
    dpi: int = 200                # 2026-09-12 に150→200へ変更
    fmt: str = "png"             # 'png' | 'jpg'
    jpeg_quality: int = 90       # jpg のときのみ

@dataclass(frozen=True)
class ExportProgress:
    current: int                 # 1 始まり
    total: int
    path: Path                   # 今書いたファイル
    message: str                 # 日本語

@dataclass
class ExportResult:
    output_dir: Path
    files: list[Path]

def export_pages(
    src: Path | str, indices: Sequence[int] | None = None, *,    # None = 全ページ（0 始まり）
    options: ExportOptions = ExportOptions(),
    out_dir: Path | None = None,                                  # None = 元と同じ場所
    password: str | None = None,
    progress: Callable[[ExportProgress], None] | None = None,
    cancel: Callable[[], bool] | None = None,
) -> ExportResult
    # 出力先: naming.output_dir(src, options.fmt) → yy-mm-dd_元名_png/
    # ファイル名: naming.numbered_name(src, 元ページ番号(1 始まり), ext) → 元名_p003.png（選択ページでも元番号を保つ）

def export_refs(
    refs: Sequence[PageRef], base: Path, *,                       # 編集中の PageList から。回転を反映
    options: ExportOptions = ExportOptions(),
    out_dir: Path | None = None,
    passwords: dict[Path, str] | None = None,
    page_numbers: Sequence[int] | None = None,                    # v0.4.0: ファイル名の番号（1 始まり・画面上の何ページ目か）
    progress=None, cancel=None,
) -> ExportResult
    # base は出力フォルダ名・ファイル名の基準（通常は page_list[0].source_path）。
    # 番号は page_numbers（5, 8 ページ目だけ書き出せば _p005, _p008）。省略時は並び順 1..n。数が refs と違えば ValueError
```

- 描画は `PdfDocument.render_page(index, dpi=options.dpi, rotation=...)`。PIL の `save()` で書く
- `cancel()` が True なら `ExportCancelled`（書き終えたファイルは残す）
- 文字列指定は UI 側で `pageops.parse_page_spec()` を通してから `indices` に渡す

---

## core/batch.py — フォルダ一括処理（Phase 5 で実装済み）

```python
class BatchCancelled(Exception)

@dataclass(frozen=True)
class BatchItemResult:
    path: Path
    ok: bool
    original_size: int
    output_size: int | None      # 圧縮: 出力サイズ / 書き出し: None
    output: Path | None          # 圧縮: 出力 PDF / 書き出し: 出力フォルダ
    message: str                 # 成功なら空、失敗なら日本語の理由

@dataclass(frozen=True)
class BatchProgress:
    index: int                   # 1 始まり
    total: int
    path: Path
    message: str

@dataclass
class BatchResult:
    items: list[BatchItemResult]
    ok_count: int                # property でも可
    fail_count: int

def list_pdfs(folder: Path | str, recursive: bool = False) -> list[Path]     # 名前順。*.pdf のみ

def batch_compress(
    folder: Path | str, *, target_mb: float | None = None, preset: str | None = None,   # どちらか必須
    recursive: bool = False, out_dir: Path | None = None,
    progress: Callable[[BatchProgress], None] | None = None, cancel: Callable[[], bool] | None = None,
) -> BatchResult

def batch_export(
    folder: Path | str, *, options: ExportOptions = ExportOptions(),
    recursive: bool = False, out_dir: Path | None = None,
    progress=None, cancel=None,
) -> BatchResult
```

- 1 件失敗しても止めない。`PdfError` / `GhostscriptError` は `BatchItemResult.message` に日本語で入れる
- 暗号化 PDF はバッチではスキップ扱い（ok=False, message='パスワード付きのためスキップ'）
- `cancel()` が True なら `BatchCancelled`（それまでの items を持たせる: `e.partial: BatchResult`）

---

## UI 骨格（Phase 3 で確定。Sonnet フェーズのパネルはこの範囲だけを使う）

### utils/worker.py

```python
def pil_to_qimage(img: PIL.Image.Image) -> QImage

class Worker(QRunnable):
    signals.finished: Signal(object)     # 戻り値
    signals.error:    Signal(str, object) # (日本語メッセージ, 例外)
    signals.progress: Signal(object)     # fn が progress(x) に渡したもの
    signals.cancelled: Signal(object)    # 中断時の部分結果（例: BatchCancelled.partial）。無ければ None
    def __init__(self, fn, *args, **kwargs)
        # fn のシグネチャに 'progress'/'cancel' があれば自動注入。
        # **kw で下位関数へ丸ごと転送するだけの関数（VAR_KEYWORD あり。例: compress_preset）にも注入する
        # （fn 側が実際に受け取れるかはシグネチャで判断できないため、渡して問題なければ常に注入）
        # 例外の型名が '...Cancelled' で終わる、または cancel() が True の状態で例外が出た場合は
        # cancelled を emit する（getattr(e, "partial", None) があればそれを一緒に渡す）
    def cancel(self) -> None
    def start(self, pool: QThreadPool | None = None) -> Worker

@dataclass(frozen=True)
class ThumbRequest: key, source_path, source_index, rotation, width

class ThumbnailWorker(QThread):          # 常駐。要求は後入れ先出し
    ready:  Signal(str, QImage)
    failed: Signal(str, str)
    def set_password(self, path: Path, password: str)
    def request(self, req: ThumbRequest)
    def clear_queue(self)
    def close_documents(self)
    def stop(self)
```

- `render_thumbnail` が `PdfError` 以外の想定外例外を出したときは、そのファイルの
  キャッシュ済み `PdfDocument` を閉じて `_docs` から捨てる(2026-09-13〜)。
  1回の失敗で以後そのファイルの全ページが失敗し続けるのを防ぐため。

### ui/thumbnail_view.py

```python
THUMB_SIZES = {"小": 120, "中": 180, "大": 240}; DEFAULT_THUMB_WIDTH = 180

class ThumbnailModel(QAbstractListModel):
    page_list_changed: Signal()
    page_list: PageList | None          # property
    def set_page_list(self, pl: PageList | None)
    def set_password(self, path, password)
    def thumbnail_width() / set_thumbnail_width(width)
    # 変更操作（PageList を直接触らず必ずこちらを使う）
    def remove_pages(rows) / rotate_pages(rows, delta) / move_pages(rows, to)
    def append_pdf(path, password=None) -> int
    def insert_pdf(path, at: int, password=None) -> int
    def undo() -> bool / redo() -> bool
    # data(): DisplayRole=ページ番号, DecorationRole=QPixmap（未描画はプレースホルダ）, UserRole=PageRef

class ThumbnailDelegate(QStyledItemDelegate):
    # 選択中のセルに太い枠（BORDER_COLOR/BORDER_WIDTH）を上書き描画する（2026-09-15〜）。
    # 既定の背景ハイライトだけだとサムネイル画像に隠れて選択が分かりにくかったため

class ThumbnailView(QListView):
    page_activated: Signal(int)          # ダブルクリック（MainWindow._open_viewer_at が受け、そのページからビューアで開く）
    selection_changed: Signal(list)      # 選択行（昇順）
    def selected_rows(self) -> list[int]
    def select_rows(self, rows)
    def set_thumbnail_width(self, width)
    # setItemDelegate(ThumbnailDelegate(...)) 済み
```

### ui/main_window.py

```python
class MainWindow(QMainWindow):
    gs_path: Path | None; gs_version: str | None     # gs_version は起動後に裏で調べて後から入る（それまで None）
    settings: QSettings          # QSettings()。組織名/アプリ名は __init__ で設定済み
    model: ThumbnailModel; view: ThumbnailView; tabs: QTabWidget; panels: list[PanelBase]
    page_list: PageList | None           # property
    def current_source(self) -> Path | None
    def open_pdf(self, path) -> bool     # 暗号化ならパスワードを聞く。変更ありなら破棄確認
    def append_pdf(self, path) -> bool
    def show_error(self, message: str, title="エラー")
    def password_for(self, path: Path) -> str | None      # そのファイルを開くのに使ったパスワード
    def passwords_dict(self) -> dict[Path, str]            # export_refs 等に渡す用の一覧
    def run_worker(self, fn, *args, on_finished=None, on_error=None, on_progress=None, on_cancelled=None,
                   background=False, **kwargs) -> Worker
    # background=True: 裏の軽い処理（ビューアの描画・更新確認・gs の版番号）。終了時の「実行中の処理」に数えない
    # ツールバー: act_open / act_append / act_save / act_undo / act_redo / act_rot_l / act_rot_r
    #            / act_delete / act_select_all(Ctrl+A) / size_combo（選択はQSettingsの'thumb_size'に永続化）
    # ステータスバー: lbl_doc / lbl_gs / gs_recheck_btn（Ghostscript未検出時のみ表示。押すとキャッシュを
    #   クリアして再検出し、全パネルの on_document_changed() を呼び直す）
    # 終了時（closeEvent）: 実行中の run_worker ジョブが残っていれば確認ダイアログを出し、
    #   Yesなら全ワーカーに cancel() してから待つ（Noなら閉じない）
    #   _shutdown_threads(): サムネイルスレッドを止めてスレッドプールを待つ。以後ビューアの描画要求は無視する
    #   （終了中の pdfium に触れると異常終了するため）。更新による再起動（_force_quit）でも必ず通る
```

### ui/panels/base.py

```python
class PanelBase(QWidget):
    title: str
    def __init__(self, window: MainWindow, parent=None)     # self.window_ に保持
    def on_document_changed(self) -> None                   # フック
    def on_selection_changed(self, rows: list[int]) -> None # フック
```

パネルの実装ルール:
- 重い処理は必ず `window_.run_worker(...)` 経由。core 関数の `progress` / `cancel` は自動で配線される
- 対象ページは `window_.view.selected_rows()`（0 始まり）。`PageRef` は `window_.page_list[row]`
- Ghostscript が無いときは `window_.gs_path is None`。圧縮パネルは自分を無効化して理由を表示する
- MainWindow の `_add_panel()` にある PlaceholderPanel を本実装に差し替える
- ジョブ実行中は入力欄も触れないようにする（`_set_running_ui(bool)` という名前で統一。
  実行開始時に `True`、`_reset_running_state()` の中で `False` を呼ぶ）。実行中に値を変えても
  開始時のスナップショットに反映されないので、変えられる見た目のまま放置すると誤解を招く


### Phase 4 で実装したパネル（ui/panels/*.py）

タブの表示順は `MainWindow.__init__` の `for panel_cls in (ExportPanel, CompressPanel, PageOpsPanel, BatchPanel)`
で決まる（2026-09-15〜、画像書き出しが最初。それまでは圧縮が最初だった）。
`win.panels[N]` のインデックスもこの順（テストの `export_panel()`/`compress_panel()` 等のヘルパー参照）。

- `ExportPanel`: 全ページ / 選択ページ / 範囲指定(`parse_page_spec`) で `export_refs` を実行（pageops の回転・並べ替えを反映）。
  左のサムネイル選択と「対象ページ」コンボは自動連動する(選択あり→選択ページ、選択解除→全ページ)。
  「範囲指定」を選んでいる間はこの自動連動を止める(手動入力を上書きしない)。既定 dpi は 200(2026-09-12〜)
- `CompressPanel`: 目標サイズ / プリセットで `window_.current_source()` を圧縮。出力先は常に元と同じフォルダ。
  目標サイズの初期値は 28MB(多くのアップロード先にある30MB制限を意識した値。2026-09-12〜)
- `PageOpsPanel`: 範囲指定選択、任意位置への PDF 挿入（`model.insert_pdf`）、分割（`page_list.export_subset` / `export_split_all`、別スレッド実行）
- `BatchPanel`: フォルダ指定で `batch_compress` / `batch_export`。結果は `QTableWidget` に一覧表示、キャンセル時は `partial` があれば表示する。
  2026-09-15〜「①対象フォルダ→②処理内容→③実行」の3ステップ構成に変更。`folder_edit`/`recursive_check`/
  各モードの設定が変わるたびに `_update_summary()` が `list_pdfs()` で対象件数を数え直し、
  `folder_status_label` に「◯件のPDFを○○します」と実行前プレビューを表示、`run_btn` の有効/無効も
  それに応じて自動更新する（フォルダ未指定・無効・PDF無し・Ghostscript無しなら押せない）。
  クリックしてからエラーダイアログを出す方式はやめ、事前に分かるようにした

いずれも `PanelBase` を継承し、`window_.run_worker()` 経由でのみ core を呼ぶ。
`QMessageBox` 等のモーダルは offscreen テストでは固まるため、テストでは `window_.show_error` を monkeypatch すること。

`MainWindow.settings`(`QSettings`)は組織名/アプリ名を `QCoreApplication.setOrganizationName/setApplicationName`
で設定してから引数無し `QSettings()` で作る。`QSettings("org", "app")` の2引数コンストラクタは常に
NativeFormat 固定で、テストで `setDefaultFormat(IniFormat)` を当てても実レジストリに書きに行ってしまうため
（実際に一度汚した→`.clear()`で除去した経緯あり）。テストの `win` フィクスチャは `tmp_path` を使い
`QSettings.setDefaultFormat(IniFormat)` + `setPath(IniFormat, UserScope, tmp_path)` で隔離すること。

---

## exe化（PyInstaller、v1完了後に追加）

- `pdftool.spec`: ビルド定義。`build.bat` から使う（`.venv\Scripts\pyinstaller --noconfirm pdftool.spec`）
- 出力: `dist\PDFユーティリティ\`（**onedir** / windowed、約200MB。v0.4.0 で onefile から変更。
  onefile は起動のたびに全体を一時フォルダへ展開し Defender の検査も走るため、起動が 4〜8 秒かかっていた → 約 2 秒）。
  UPX は使わない。Ghostscript は `_internal/gs/` に入り、`sys._MEIPASS` は `_internal` を指す
- pypdfium2 のネイティブDLL（pypdfium2_raw）は `collect_all` で明示的に同梱している
  （pyinstaller-hooks-contrib に標準フックはあるが、バージョン差異対策として明示）
- **Ghostscript は同梱する**（2026-09-13〜。PLAN.md のライセンス注意を参照）。
  `build.bat` が先に `scripts/bundle_ghostscript.py` を実行し、実機の Ghostscript インストールから
  `bin/{gswin64c.exe, gsdll64.dll}` + `Resource/` + `lib/` + `iccprofiles/` だけを `vendor/gs/` へ
  コピーする（doc/examples/アンインストーラは除外。約66MB→約42MB）。`vendor/` は git 管理しない。
  `pdftool.spec` はこれを `gs/...` としてバイナリ内に埋め込み、`gs_locator.find_ghostscript()` が
  `sys._MEIPASS/gs/bin/...` を PATH/Program Files より優先して探す（ソース実行時は `_MEIPASS` が
  無いのでこの分岐は素通りし、従来通り外部インストールを検出する＝`run.bat` は影響を受けない）
- `src/pdftool/__main__.py` に `sys.excepthook` を追加。exe化(--windowed)するとコンソールが無く
  素の例外が消えてしまうため、`%TEMP%\pdftool_error.log` に書き出し、QApplication があれば
  ダイアログでも通知する
- 実機で `dist\PDFユーティリティ.exe` の起動・日本語PDFのオープン・サムネイル描画まで動作確認済み。
  Ghostscript の同梱についても、`ProgramFiles`/`ProgramFiles(x86)` を存在しないパスに向けて外部検出を
  塞いだ状態で実際に起動し、`_MEIPASS` に展開された `gs/bin/gswin64c.exe` が実際に PDF 変換に
  成功することを確認済み（外部インストール無しで単体動作する）


---

## ドラッグ&ドロップ（2026-10-06〜。並べ替えは同日中に作り直し）

### ページの並べ替え: マウス操作を自前処理（Qt 標準のドラッグは使わない）
Qt 標準の内部ドラッグ（`QAbstractItemView.startDrag` → Windows では OLE の `DoDragDrop`）で作ったところ、
**実機でカーソルが「×」になり落とせなかった**（ハンドラ単体は accept を返していたので、OLE 側との噛み合わせ。
offscreen では QDrag が即キャンセルされ再現できなかった）。そのため `ThumbnailView` は
`setDragEnabled(False)` + `DragDropMode.DropOnly` にして、押下・移動・離すを `mouse*Event` で処理する。

- 押下: 左ボタンでアイテムを押したら位置と行を記録して `super()`（通常の選択処理）
- 移動: しきい値（`QApplication.startDragDistance()`）未満は何もしない（手ぶれで選択範囲を広げない）。
  超えたとき、押した行が選択済みなら並べ替えモード（`reordering`）に入る。選択外のアイテムからは通常の範囲選択、
  余白からは通常のラバーバンド選択。並べ替え中は `super().mouseMoveEvent` を呼ばない
- 表示: 挿入位置の青い縦線、カーソルの横に「Nページを移動」の目印、カーソルは握り手。
  上下端では `QTimer`(30ms) でカーソルを動かさなくてもスクロールし続ける
- 離す: `model.move_pages(rows, to)` → 移動後の位置を再選択。Esc で取り消し（`keyPressEvent`）
- `super().mouseReleaseEvent` を通さないので、`setState(NoState)` で Qt の「範囲選択中」状態を自分で戻す
  （戻さないと次のマウス移動が範囲選択扱いになる）
- テストは `QMouseEvent` を `viewport` に `sendEvent`（`QTest.mouseMove` は押下ボタン状態を持たない）

### 外部ファイル（エクスプローラーからの PDF・画像）のドロップ: Qt 標準の D&D
- `mimeData().hasUrls()` で判定し、`.pdf` と画像拡張子のみ受け付け。`dragEnter/Move/Drop` を自前で accept
  （Qt 既定はアイテム上のドロップを拒否しうる）
- **ドロップ動作は必ず Copy**。Move を返すとエクスプローラーが元ファイルを削除する
- ドロップ時に `files_dropped(paths: list, to: int, shift: bool)` を emit。`MainWindow._on_files_dropped` が
  文書あり → `insert_pdfs(paths, to)`、文書なし/Shift → `open_pdf(paths[0])` + 残りを末尾に結合
- `_drop_target(pos) -> (to, QLine)`: 行ごとの帯（y 範囲）の中で x がアイテム中心より左なら直前、右なら直後。
  帯が無ければ先頭より上=0・最下行より下=末尾・行間=最寄りの行。線は `paintEvent` で描画
- `MainWindow.dropEvent`（サムネイル外）は末尾に結合
- 実マウスでの外部ドロップ（OLE）はこの環境では再現できず、合成 `QDropEvent` で検証している
  （`QMimeData` は所有されないので参照を保持すること。手放すと pytest の repr 時にクラッシュする）

### 実デスクトップでの検証で判明したこと（2026-10-06）
実画面で OS のマウス入力（`SetCursorPos`/`mouse_event`）を送り、別ウィンドウから `QDrag`（URL）で
ドロップする形で検証した（ハンドラ単体のテストでは見つからなかった不具合）。
- **並べ替え**: 実マウスで正常（挿入線・握り手・移動結果とも期待どおり）
- **`viewport().acceptDrops()` が False のままだった**: `QAbstractScrollArea` で実際にドロップを受けるのは viewport。
  view 側だけ `setAcceptDrops(True)` だと、外部ファイルのドラッグが一覧に届かず親ウィンドウへ素通りし、
  「落とした位置に挿入」されず末尾に結合され、挿入線も出なかった → `self.viewport().setAcceptDrops(True)` を明示
- **ウィンドウ側の dragEnter/dropEvent が提案された動作（Move）をそのまま返していた**: エクスプローラーからの
  ドラッグは同じドライブだと Move が提案され、返すと**元ファイルが削除されうる** → 常に `CopyAction` を返す
- 修正後の実画面での再検証は未実施（途中でユーザーが中断。単体テストでは viewport の acceptDrops と Copy 固定を検証済み）
- 検証用ハーネスは使い捨て（scratchpad）。実マウスを動かすので、実行前に「クリック位置の下が自プロセスのウィンドウか」を
  `WindowFromPoint` で確認してから押す作りにしてあった

### プレビュー（右クリックの「プレビュー」）の ＜ ＞ 移動
（v0.4.2 から、ダブルクリックはビューアを開く。プレビューは右クリックメニューから `MainWindow._preview_page(row)`）
`ui/preview_dialog.PagePreviewDialog(image, title, parent, *, count, row, request, title_fn)`。
`count > 1` かつ `request(row, on_ready)` があると下に「＜ 3 / 12 ＞」バーが出る（←/→・PageUp/PageDown・Home/End も可）。
`MainWindow._preview_page` は開いた時点の `pl.pages` のスナップショットを使い、`_render_ref_image`
（回転・トリミング反映、110dpi）をワーカーで実行。見たページは辞書に覚え、読み込み中に閉じられた場合は
`_alive` で結果を捨てる。仕上げのプレビューは `count=1` で従来どおりボタン無し。

---

## 追加機能（2026-10-06）: 画像取り込み・トリミング・白紙検出・スタンプ・面付け

すべて `core/` に GUI 非依存で実装（PySide6 を import しない）。

### core/document.py（追記）

```python
Crop = tuple[float, float, float, float]         # (左, 上, 右, 下) の余白。ページ幅/高さに対する割合 0..1
def validate_crop(crop: Crop | None) -> Crop | None    # 全部0→None、負数/残らない→ValueError
def rotate_crop(crop: Crop, rotation: int) -> Crop      # 時計回り rotation 度に回した見た目での余白へ換算

PdfDocument.render_page(index, *, dpi=150.0, rotation=0, crop=None)
PdfDocument.render_thumbnail(index, *, width=180, rotation=0, crop=None)   # width はトリミング後の横幅
```

トリミングの基準は「PDF 内 /Rotate を適用した、ユーザー回転(ref.rotation)前の見た目」。
保存時は `transfer_rotation_to_content()` で /Rotate を内容へ焼き込んでから mediabox/cropbox を縮め、その後に
ref.rotation を掛ける（`pageops.apply_crop_to_page`）。

### core/pageops.py（追記）

- `PageRef.crop: Crop | None = None`（frozen。`__post_init__` で `validate_crop`）
- `PageList.set_crops(mapping: dict[int, Crop | None])` — 1 回の Undo で戻せる。変化が無ければ積まない
- `prepare_pages(pages, writer, passwords=None, *, upright=False, stamps=None, progress=None, cancel=None) -> Iterator[PageObject]`
  回転・トリミング・スタンプを反映したページを writer へ追加して yield。`upright`/`stamps` のときは /Rotate を
  焼き込んで回転 0 にする（面付け・スタンプ用）。それ以外は従来通り /Rotate の加算だけ
- `write_pages(pages, dest, passwords=None, *, stamps=None, progress=None, cancel=None)`、
  `PageList.save(dest=None, *, stamps=None, progress=None, cancel=None)`
- `WriteProgress(current, total, message)` / `WriteCancelled`（名前が Cancelled で終わる→Worker が中断扱い）
- `check_dest(pages, dest)`（元ファイルの上書き拒否＋連番＋mkdir）、`_atomic_write(writer, dest)`

### core/images.py

```python
IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".bmp", ".gif", ".tif", ".tiff", ".webp")
def is_image(path) -> bool
def image_to_pdf(src, dest_dir=None) -> Path       # 1画像=1ページ(複数フレームTIFF等は全フレーム)。長辺=A4長辺(842pt)
def convert_images(paths) -> list[Path]             # PDF はそのまま、画像は一時PDFに。順序保持（ワーカーで呼ぶ）
```

EXIF の向きを反映、アルファは白背景に合成。変換結果は `utils/tempfiles` に「一時PDF→元の画像」を登録し、
`utils/naming`（output_file / output_dir / numbered_name）が `origin_of()` を通すので、
**保存・書き出しの名前と場所は元の画像が基準**になる。一時フォルダはプロセス終了時(atexit)に削除。

### core/trim.py / core/blank.py

```python
class ScanCancelled(Exception); ScanProgress(current, total, message)
content_margins(doc, index, *, pad_mm=5.0, dpi=50.0, edge=0.015) -> Crop | None    # 白紙は None
auto_crops(refs, indices, *, pad_mm=5.0, unify=False, passwords=None, progress=None, cancel=None) -> dict[int, Crop|None]
manual_crops(refs, indices, *, left_mm=0, top_mm=0, right_mm=0, bottom_mm=0, passwords=None) -> dict[int, Crop|None]

SENSITIVITY_STRICT/NORMAL/LOOSE = 0.0002 / 0.001 / 0.004     # インクの割合の上限
ink_ratio(gray, edge=0.04) -> float
detect_blank_pages(refs, *, sensitivity=NORMAL, dpi=40, edge=0.04, passwords=None, progress=None, cancel=None) -> list[int]
```

検出は低解像度のグレー描画。インクの境目は紙の地の色から決める（灰色がかった紙でも判定できる）。
外周は無視し、孤立した 1px（ごみ）は捨てる。白紙判定は ref.crop 適用後の見た目。自動では削除せず、
UI（`ui/panels/cleanup_groups.py`）が見つけたページを**選択**するだけ。結果適用時に
`pl.pages is snapshot` でページ構成の変化を検出し、変わっていたら適用しない。

### core/stamp.py

```python
@dataclass(frozen=True) class TextStamp: text, position, size_pt, color, opacity, angle, margin_pt, border, bold, start, skip_first
    # text 中の {n}=ページ番号 {total}=総ページ数。position は POSITIONS（7箇所）
page_number_stamp(...) / watermark_stamp(text, ...) / label_stamp(text, ...)
render_stamp_image(stamp, text) -> RGBA        # Pillow で描画（Windows の日本語フォント）。1pt=4px
class StampPainter(writer): stamp_page(page, stamps, index, total)
```

アルファ付き(SMask)の画像 XObject として重ねる（日本語フォントの埋め込み不要）。同じ内容の画像は 1 オブジェクトを
全ページで共有。**`flate_encode()` は圧縮済みの新オブジェクトを返す**（in-place ではない。これを忘れると
透かしで 17MB になった）。

### core/impose.py

```python
@dataclass(frozen=True) class ImposeSpec: cols=2, rows=1, paper="A4", landscape=None, margin_mm=8, gutter_mm=4, right_to_left=False, border=False
PRESETS = {"2in1": ..., "4in1": ...};  PAPER_SIZES_MM
cell_rects(spec) -> list[(x, y, w, h)]          # 読む順の各枠（原点は用紙左下）
impose_pages(pages, dest, spec, passwords=None, *, stamps=None, progress=None, cancel=None) -> Path
```

ページは `prepare_pages(upright=True)` で見た目どおりに整えてから、枠に収まる最大倍率（縦横比維持）で中央に配置。
スタンプは元のページへ先に重ねる。

### UI

- `ThumbnailView.wheelEvent`: 1ノッチ=サムネイル高さの1/4（Qt 既定は IconMode で 1 行×3 前後と大きく飛ぶ）。
  タッチパッドの精密スクロール(pixelDelta)はそのまま。Ctrl+ホイールは無視
- 画像のドロップ/ダイアログ: `MainWindow._on_files_dropped` が画像を含むとき `convert_images` をワーカーで実行してから
  `_merge_files`。`open_files(paths)`（先頭を開き残りを末尾に結合。起動引数・「開く」ダイアログが使う）
- `ThumbnailModel.set_crops(mapping)`: 選択を保ったまま該当サムネイルだけ描き直す。キャッシュキーに crop を含む
- タブ順: 画像書き出し / 圧縮 / ページ操作 / **仕上げ** / バッチ（`win.panels[N]` もこの順）
- `ui/panels/cleanup_groups.py`（BlankPageGroup / TrimGroup、PageOpsPanel 内。スクロール可）、
  `ui/panels/finish_panel.py`（FinishPanel。`build_output` / `render_preview` はワーカーから呼ぶ純粋関数）、
  `ui/preview_dialog.py`（PagePreviewDialog を main_window から切り出し）

### 不具合調査で直したこと（2026-10-06）

- **CropBox が MediaBox より小さい PDF**: スタンプ位置・面付けの倍率/配置が MediaBox 全体を基準にしていて、
  スタンプが見えない範囲に出る・面付けで小さく偏って置かれていた。`prepare_pages` が /Rotate を焼き込んだ直後に
  `normalize_to_visible_box(page)`（MediaBox/CropBox を両者の共通部分＝実際に見える範囲に揃える）を呼ぶように修正
- 画像を開く/結合する流れで、ステータスバーの「画像を変換しています…」が残り続け、文書情報（`lbl_doc`）が
  隠れたままになっていた → `_merge_files` の先頭で `clearMessage()`。`statusBar().showMessage` の間は
  `addWidget`（非 permanent）のウィジェットが隠れる点に注意
- `auto_crops`: ほとんど何も残らない結果（点だけのページ等）で `validate_crop` が ValueError を出し、
  選択全体の処理がエラーになっていた → そのページだけ飛ばす
- 向きの違うページを `unify=True` でそろえると、全体を含む範囲＝トリミングなしになるのは仕様どおり（不具合ではない）

---

## v0.4.0 の追加（2026-10-22）

### 画像書き出しのファイル名（core/export.py）

`export_refs(..., page_numbers=...)` を追加（上の export_refs 参照）。ExportPanel は選択行から
`page_numbers=[行番号 + 1, ...]` を渡し、`_p001` ではなく画面上の実際のページ番号で保存する。

`export_refs(..., stamps=None, redactions=None, inks=None)` を追加。指定は `write_pages` と同じ形
（redactions・inks のキーは refs の何番目か）。どれかがあれば一時 PDF に反映してから画像にし、一時 PDF は消す。
ExportPanel の「墨消し・書き込みなどの修正を反映する」（既定オン）が `FinishPanel.current_edits(refs)` で集めて渡す。
墨消し・書き込みは仕上げタブのチェックに関係なく反映、ページ番号・透かし・ラベルはチェックしたものだけ、面付けは含めない。

### スピンボックス・コンボボックスの矢印（ui/theme.py）

Qt のスタイルシートは CSS の border 三角形を描けず灰色の四角になるため、`_make_arrow()` で矢印 PNG を生成し、
`QSS_TEMPLATE` の `{{ARROW_UP}}` / `{{ARROW_DOWN}}` を `_build_qss()` で `url()` に置き換えて `apply_theme` に渡す。

### 自動更新（utils/updater.py）— フォルダ形式

```python
ASSET_NAME = "PDFUtility.zip";  STAGING_DIR = "_update"
check_latest(current=__version__, *, opener=urlopen) -> UpdateInfo | None
download_update(info, dest, progress=None) -> Path            # サイズ・sha256 を検証
extract_update(zip_path, staging) -> Path                      # exe と _internal/ のあるフォルダを返す
prepare_update(info, app_dir, progress=None) -> Path          # app_dir/_update.zip → app_dir/_update/
apply_and_restart(staged, current_exe=None) -> None            # バッチで差し替えて再起動
```

バッチは `_internal` → `_internal_old` の退避を、アプリが終わってロックが外れるまで繰り返し、
新しい `_internal` と exe を入れてから起動する。途中で失敗したら `_internal_old` を戻して古い版を起動する。
`scripts/release.py` は `dist/PDFユーティリティ/` をフォルダ名ごと `PDFUtility.zip` にして Release に添付する。
v0.3.3 以前（`PDFUtility.exe` を探す）からは自動更新されない（初回だけ手で入れ替え）。

### ページを半分に分ける（core/pageops.py）

```python
SPLIT_MODES = {"lr": ..., "rl": ..., "tb": ...}
split_crops(crop, rotation, mode) -> list[Crop | None]   # 見た目の半分 2 つ（読む順・回転前の基準）
PageList.split_pages(indices, mode="lr") -> int           # 1 回の Undo で戻せる
ThumbnailModel.split_pages(rows, mode) -> int
```

元ページを複製せず、同じページを半分ずつトリミングした PageRef 2 つに置き換える（保存・面付け・書き出しは既存の
トリミング処理がそのまま効く）。既にトリミング済みなら残っている範囲を半分にする。UI は PageOpsPanel の
「ページを半分に分ける」グループ。

### 墨消し（core/redact.py）

```python
Rect = tuple[float, float, float, float]    # (左, 上, 右, 下) 見た目のページに対する割合
normalize_rect(rect) -> Rect | None;  normalize_rects(rects) -> tuple[Rect, ...]
paint_redactions(img, rects) -> Image
render_redacted(path, index, rotation, crop, rects, password=None, dpi=200) -> Image
add_image_page(writer, img, dpi=200) -> PageObject
```

`prepare_pages` / `write_pages` / `impose_pages` に `redactions: dict[int, Sequence[Rect]]`（出力の何ページ目か）を追加。
該当ページは見た目どおり 200dpi でレンダリング→黒塗り→画像 1 枚のページ（Flate。白黒なら DeviceGray）に置き換える。
上に黒い四角を重ねるだけだと下の文字が残るため。スタンプはその後に重ねる。

UI: `ui/redact_dialog.py`（RedactCanvas / RedactDialog）。FinishPanel が `{PageRef: (Rect, ...)}` で指定を持ち、
保存時に `marks_by_index(refs, marks)`（墨消し・書き込み共通）で番号へ直す。回転・トリミングで PageRef が変わると指定は外れる
（ずれた位置を塗らないため。パネルに「外れた指定」の件数を出す）。出力名は墨消しだけなら `_redacted.pdf`。
`RedactDialog.apply_to_all()`（`apply_all_btn`）はいまのページの範囲を全 `PageRef` に足す（同じ範囲は二重にしない・元からある指定は残す）。
`clear_all()`（`clear_all_btn`）は `_confirm_clear_all()` の確認後に全指定を消す。件数と結果は `count_label`、`page_label` は「1 / 12」だけ。

### 手書きの書き込み（core/ink.py、ui/ink_tools.py、ui/viewer.py）

```python
@dataclass(frozen=True) class Stroke: kind("pen"|"marker"), color(r,g,b), width(ページ幅に対する割合), points((x,y)…)  # 座標は 0〜1・左上原点
distance_to_stroke(stroke, x, y, aspect=1.0) -> float          # 消しゴムの当たり判定
draw_strokes(writer, page, strokes) -> None                     # ベクターで重ねる。蛍光ペンは /BM /Multiply
```

`prepare_pages` / `write_pages` / `impose_pages` に `inks: dict[int, Sequence[Stroke]]`（出力の何ページ目か）を追加。
書き込みはスタンプ・墨消しの後（一番上）に重ねる。座標は回転・トリミング後の見た目基準（墨消しと同じ）。

UI: `ViewerWidget` が書き込みレイヤー（`{PageRef: [Stroke]}`）を持つ。`ink_marks()` / `ink_count()` / `ink_dirty` /
`mark_ink_saved()` / `clear_ink()` / `undo_ink()` / `clear_page_ink()` / `set_tool()` / `set_ink_visible()`。
`_PageView` がマウスを線にする（動きが止まって `HOLD_MS`=550ms で始点→現在点の直線に確定、以降は終点だけ動く）。
FinishPanel の「書き込みを含める」が `ink_marks()` を読んで保存し、成功したら `mark_ink_saved()`。
`MainWindow.has_unsaved()`（ページ編集 or 未保存の書き込み）を、文書を開く・更新・終了の確認に使う。
書き込みは PageRef に紐づくので、回転・トリミングで PageRef が変わると外れる（Undo で戻れば復活）。

### ビューアの拡大・移動（ui/viewer.py）

`_Stage` が左右の `_PageView` を置く台で、全体表示の大きさを `zoom`（1.0〜6.0）倍して `pan` だけずらした位置に子を動かす。
子の描き方・書き込みの座標（ページに対する割合）は変わらない。ページが台の外へ消えないよう `pan` は範囲内に収め、
台より小さい向きは動かさない。`ViewerWidget` は `zoom` / `set_zoom()` / `stage.zoom_by()` / `stage.fit()` / `stage.pan_by()`。
操作: Ctrl+ホイール（カーソル位置を中心に拡大）、＋/－/0 キー、ボタン、ダブルクリック（2.5 倍⇔全体）、ドラッグ・ホイール・
矢印キーで移動（拡大中の矢印はめくらず移動。PageUp/Down・Space でめくる）、中ボタンドラッグ（ペン選択中でも移動）。
拡大していないときの通常ホイールはページめくり。めくると拡大したまま左上から見る。
`zoom >= HI_ZOOM(2.0)` で見ているページだけ `HI_DPI(300)` で取り寄せ直す（`_hires`、最大 `HI_LIMIT` 枚）。
そのため `RequestFn` は `(ref, on_ready)` と `(ref, on_ready, dpi)` の両方で呼ばれる。

## 起動と動作の軽量化（2026-10-24）

- 起動（Python 起動〜ウィンドウ表示、手元の中央値）: 1.77 秒 → 0.94 秒
  - `theme.apply_theme`: 書体はアプリのフォント（`setFamily("Yu Gothic UI")`）で決める。QSS の `* { font-family }` は
    全部品で書体を探し直すので使わない
  - Ghostscript の版番号（`gs -v` の起動）は `_fetch_gs_version()` で裏で調べる。検出（パスの探索）だけは起動時に行う
  - `utils/updater.py` の `urllib` は使う関数の中で import（`check_latest(opener=None)`）
- ビューアの描画待ち行列（`ViewerWidget._want / _pump / _on_loaded`）: 要求は 1 件ずつ出し、めくるたびに待ち行列を
  作り直す（今のページ → 高解像度版 → 先読み: 次の見開き 2 つと前の見開き）。すばやく 10 回めくった後の待ち 1.0 秒 → 0.1 秒。
  描画に失敗したら `on_ready(None)` が呼ばれ、そのページは「このページは表示できません」と出して再試行しない

## 操作列の 1 行化・パネル切替・破棄の確認（v0.4.2）

- `ui/widgets.OverflowBar`: 部品を横 1 行に並べ、入りきらない**後ろの部品**を右端の「≫」（`more_btn`）のポップアップへ移す。
  `add(w)` / `add_separator()` / `set_wanted(w, on)`（出さない間は幅を取らない）/ `hidden_widgets()`。
  QToolBar の「≫」は QMainWindow の外では隠れた部品を出せないため自前。ポップアップは縦並び。区切り線で終わらせない。
  レイアウトの SizeConstraint は SetNoConstraint（幅の下限は `minimumSizeHint`）。
- `ViewerWidget.bar`（OverflowBar）に 一覧に戻る・見開き・ずらす・ズーム → 区切り → ツール → 色と太さ → 区切り → 書き込みの操作 の順に並ぶ。
  ページ送り（`prev_btn` / `page_label` / `next_btn`）はバーの外の右端で常に見える。
- `InkToolBar` は QWidget をやめて **QObject**。部品（`tools_box` / `color_box` / `layer_btn` / `undo_btn` / `clear_btn` / `save_btn` …）を持ち、
  `populate(bar)` でバーに並べる。`tool_buttons` は QPushButton。色と太さ（`color_box`）はペン・蛍光ペンのときだけバーに出す。
  `clear_btn` の文言は「ページ消去」。
- `MainWindow.act_side`（右パネルの表示切替）: 出ているとき「パネルを隠す ▶」、隠れているとき「◀ パネルを表示」。Ctrl+B。`_on_side_toggled(shown)`。
- `MainWindow._open_viewer_at(row)`: サムネイルのダブルクリック（`page_activated`）でそのページからビューアを開く。
- `MainWindow._confirm_discard(action="閉じる")`: ボタンは「破棄して○○」「戻る」（既定は戻る）。action は 閉じる／開く／更新する。

## サムネイルのダブルクリックと Shift 範囲選択（v0.4.3）

- `ThumbnailView.mouseDoubleClickEvent` が `page_activated(row)` を出す（Qt 標準の `doubleClicked` は使わない）。
  画像書き出しタブ（チェックモード）は押下を自前で処理しており、Qt が「ダブルクリック」と判定しなかったため。
  Shift/Ctrl つきの素早い 2 回目は、ダブルクリックではなくふつうの押下として扱う。
- `MainWindow._open_viewer_at(row)` は**選択を変えず**、`_viewer_start` でビューアの開始ページだけ渡す
  （画像書き出しで選んだページのチェックを壊さない）。
- Shift+クリック: `ThumbnailView._select_range_to(row, add)` が、起点（`_anchor` = 最後にクリックして選んだページ。
  無ければ現在のページ）から row までを**並び順**で選ぶ。IconMode の Qt 標準 Shift 選択は格子の四角形になるため自前。
  起点は Shift+クリックでは動かない。`add` は Ctrl 併用か画像書き出しタブのとき（いまの選択に足す）。
  ページの並びが変わったら（`modelReset` / 挿入・削除・移動）起点は無効になり、現在のページにフォールバックする。

## 総点検で直した点（v0.4.5。2026-12-01）

- `core/redact.scrub(path)`: 墨消しを含む出力の後始末。ページ一覧に無いページ（リンクや注釈の参照で引きずられたもの）を空にし、
  各ページ・フォーム・模様の素材一覧を、描画命令が使うものだけに刈り込む。`_atomic_write(..., redacted=True)` が呼び、
  失敗したら `PdfError` で保存を中止する（`write_pages` / `impose_pages`）。
- `core/pageops._open_reader`: 暗号化 PDF は pikepdf で解いてから pypdf に渡す（AES-256 まで）。
  権限パスワードだけの PDF（開くパスワード無し）は、理由を書いた `PdfError`。
- `PdfDocument.render_page`: 画素数が `MAX_RENDER_PIXELS` を超えるときは `PdfError`。
- `core/stamp.stamp_scale(stamp, text)`: 大きすぎる透かしは解像度を下げる（`MAX_STAMP_PIXELS`）。
- `core/images`: 16 ビット・浮動小数の濃淡画像は 8 ビットに縮めて取り込む。
- `parse_page_spec`: 全角の数字・記号と「～〜ー−」を受ける。
- `MainWindow._confirm(title, text, ok_label)`: 「ok_label」「戻る」の確認。Yes/No は使わない。
- ビューア中は選択が見ているページになる。画像書き出しタブのチェックは `_checks_before_viewer` に覚えて、戻るときに付け直す。
- `FinishPanel`: 保存した書き込みと現在の書き込みが一致するときだけ保存済みにする（`_saved_inks`）。
- `CompressPanel.note`: ページを編集した文書では、圧縮するのは元のファイルだと表示する。
- `theme.apply_theme`: 配色はライトに固定。表・一覧・メニュー・確認ダイアログの書体は QSS で指定する。
- 右の機能パネルの最小幅は 400。バッチ画面もスクロールする。
- ツールバーの「保存」は `run_worker(write_pages, ...)` で別スレッド。書き始めた時点の並びを `PageList.mark_saved(pages)` に渡す
  （保存中の編集は未保存のまま）。保存中は「保存」を押せない。
- `MainWindow.confirm_without_redactions(refs, action, applied=())`: 墨消しの指定が反映されない出力の前に確かめる。
  PDF や画像を出力する機能を足すときは、必ず呼ぶ。`MainWindow.has_unsaved()` は未保存の墨消しの指定も数える。
  別の文書を開くと指定は消える（`FinishPanel.clear_marks`）。
- `core/batch.list_pdfs(folder, recursive, cancel=None)`: フォルダごとに中断を確かめる（`BatchCancelled`）。
  `compress_targets(pdfs)` は前回の圧縮結果（`utils/naming.is_output(path, "compressed")`）を除く。`batch_compress` も除く。
- `BatchPanel` は件数を裏で数える（古い数え直しの結果は捨てる）。



## 追加: 分割後のトリミング / 全ページ適用 / 分け方の図
- `PageRef.base: Crop | None` — 「半分に分ける」で決まった範囲（crop と同じ基準）。crop が None になる場合は base に戻る。
  `PageRef.trim`（base に対する余白トリミング分）、`PageRef.with_trim(trim)`
- `document.compose_crop(outer, inner)` / `relative_crop(outer, crop)` — base 内の割合とページ全体基準の相互変換
- `PageList.set_crops`: None は「解除」。分けたページは base（分けた範囲）に戻る
- `trim.auto_crops` / `manual_crops` は ref.base の範囲の中で検出・削る。`trim.copy_trim(refs, source, indices)` — 1 ページのトリミングを他ページへ写す
- `TrimGroup.copy_all_btn`（「このページのトリミングを全ページに適用」）、`PageOpsPanel.halve_picture` / `split_mode_pixmap(mode, width)`（分け方の図）

## 追加: ページ編集タブ（ページ操作＋仕上げの統合）と重ね表示
- タブは「画像書き出し / 圧縮 / ページ編集 / バッチ」。`MainWindow.page_edit`（`PageEditPanel`）が `PageOpsPanel`・`FinishPanel` を 1 つのスクロール画面に入れる。
  `MainWindow.panels` には従来どおり 5 つのパネルが並び（フックはそれぞれへ直接届く）、タブに載るのは `page_edit`。
  パネルを開くときは `MainWindow.show_panel(panel)`（中のパネルでも、それのあるタブを開く）。
- `PanelBase.on_activated(active)` — そのパネルのタブが表示中か。重ね表示の出し入れに使う。`PanelBase._body_layout(scroll)`
- `ThumbnailModel.set_decorator(name, fn|None)` — `fn(row, ref, pixmap, page_w_pt) -> pixmap`。`has_decorator(name)`、`visible_page_width_pt(ref)`
- `ui/overlay.py`: `paint_stamps` / `paint_split_lines` / `paint_sheet_badge`。ページ番号・透かし・ラベル（`FinishPanel`）、
  面付けの用紙番号札（同）、半分に分ける分割線（`PageOpsPanel.halve_preview_check`）を、設定を動かすたびにサムネイルへ重ねる。


---

## v0.6（2026-12-21）: 文書タブ・ドロップ選択・対象ページ・統合履歴・リボン

設計は [PLAN_v0.6.md](PLAN_v0.6.md)。**core/ は変更していない**（すべて UI 層）。

### 文書タブ（ui/session.py, ui/main_window.py）

```python
@dataclass(eq=False)
class DocumentSession:            # 1 タブ = 1 つの編集セッション
    page_list: PageList
    selection: list[int]          # 退避中のサムネイル選択
    ink: tuple | None             # 退避中の書き込み（ViewerWidget.export_ink_state）
    marks: tuple | None           # 退避中の墨消し指定（FinishPanel.export_marks_state）
    undo_kinds / redo_kinds: list[str]   # 元に戻す履歴（"pages" / "ink" / "marks"）
    def display_name(self) -> str
```

- サムネイル一覧・ビューア・各パネルは**全タブで 1 組を共有**し、切替時に退避／復元する。そのため
  `window.model` / `window.view` / `window.page_list` は従来どおり「いま表示中のタブ」を指す（パネル側の変更なし）。
- `MainWindow`: `sessions`（タブ順）, `sessions_current`, `open_tab(path)`（新しいタブで開く）,
  `open_pdf(path)`（表示中のタブの文書を置き換える。未開なら新規タブ）, `close_tab(index=None)`（未保存なら確認。
  処理の実行中は閉じない）, `session_unsaved(session)`, `set_doc_tab_position("top"|"left")`（設定 `doc_tab_position`）。
  ショートカット: Ctrl+W 閉じる / Ctrl+Tab・Ctrl+Shift+Tab 切替。
- `has_unsaved()` は全タブを見る。`open_files()`（起動引数・「開く」）は 1 ファイル 1 タブ。「結合…」は表示中の文書の末尾へ。
- `ViewerWidget.export_ink_state()/import_ink_state()`、`FinishPanel.export_marks_state()/import_marks_state()/unsaved_marks_in()` を追加。

### ドロップ時の選択（ui/drop_dialog.py）

```python
class DropChoice(Enum): NEW_TAB, HEAD, AT, TAIL
DropChoiceDialog.ask(parent, n_files, at: int | None, page_count) -> DropChoice | None
describe_position(at, page_count) -> str
```

文書を開いているときのドロップで出る。ボタンは上「別タブで開く」（Enter の既定）／中央「頭に挿入」「該当場所に挿入」「後ろに挿入」／
下「キャンセル」。`at` が None（ページ一覧の外）のときは「該当場所」を押せない。何も開いていなければ聞かずに 1 ファイル 1 タブで開く。
テストでは `window._ask_drop_choice(n, at)` を差し替える（conftest の既定は「該当場所」）。Shift+ドロップの「開き直し」は廃止。

### 対象ページ（ui/widgets.py の TargetPagesBox）

全ページ／選択ページ／範囲指定 + 全選択・全解除。選んだページはサムネイルの選択そのもの（`view.selected_rows()`）。
ページ編集タブの上部に置き、「全解除」は `window.select_none()`（Ctrl+Shift+A）。「新しい PDF として保存」「プレビュー」は
`FinishPanel.target_refs()`（選んだページ。未選択・ビューア表示中は全ページ）を対象にする。
ページ編集タブの上部（スクロールの外）に「プレビュー」「新しい PDF として保存」「キャンセル」と進み具合を固定した
（ボタンの持ち主は FinishPanel のまま。置き場所だけ PageEditPanel）。

### 元に戻す／やり直し（MainWindow.undo / redo）

ページ編集（`ThumbnailModel.page_edited`）・書き込み（`ViewerWidget.ink_edited`）・墨消しの範囲指定
（`FinishPanel.marks_edited`）を、した順に 1 本の履歴（`DocumentSession.undo_kinds`）に積む。履歴はタブごと。
ビューア自身の「1つ戻す」（U キー）で戻した分は履歴からも外れ、二重に戻らない。`ViewerWidget.redo_ink()`、
`FinishPanel.undo_marks()/redo_marks()` を追加。

### リボン（ui/commands.py, ui/ribbon.py, ui/ribbon_editor.py）

- `CommandRegistry`: 命令 id → `Command(text, action | widget)`。`MainWindow.commands` に登録（`_build_toolbar`）。
- `RibbonBar(registry, layout)`: クイックアクセス + タブ + グループ。折りたたみ可（設定 `ribbon_collapsed`）。
- 並びは `{"quick": [id…], "tabs": [{"title", "groups": [{"title", "items": [id…]}]}]}`。設定 `ribbon_layout_v1`（JSON）に保存。
  `sanitize_layout()` が知らない id を捨て、使えなければ初期配置（`DEFAULT_LAYOUT`）に戻す。
- `RibbonEditorDialog`: 命令の追加・削除・並べ替え・名前の変更・タブ／グループの追加・初期状態に戻す。
  `MainWindow.customize_ribbon()` / `apply_ribbon_layout(layout | None)`。
- 旧ツールバーは廃止。サムネイルの大きさ・文書タブの位置のコンボボックスは「表示」タブの部品として並ぶ。


### v0.6 の見た目の調整（リボン）

- 「表示」タブは廃止。ビューア・パネルの出し入れ・サムネイルの大きさ・文書タブの位置・リボンの編集は、
  上の 1 行（クイックアクセス）に常に出す。並びの区切りは `"|"`（`ribbon.SEPARATOR`）。設定キーは `ribbon_layout_v2`（旧 v1 は読まない）。
- 既定のグループ名「マイグループ」は「お気に入り項目」。空のグループには追加のしかたの案内を出す。
- 暗い配色の見た目。アイコンは `ui/icons.py` に SVG をコードで持ち（`ICONS[命令 id]`）、`icon_for(id)` が QIcon にする。
  アイコンは QAction に付ける（ボタンに付けると、有効・無効が変わるたびに消える）。
- 右の機能パネルは起動時は隠し、リボンの該当の項目（画像書き出し・ページ番号・墨消しなど）を押したときに開く（`MainWindow._open_panel`）。
  上の行の「パネルを表示／隠す」でも出し入れできる（Ctrl+B）。
- 右パネルはタブの見出しを出さず、上に項目名と閉じるボタン（`MainWindow.side_panel` / `side_title`）。リボンで押した項目の設定だけを見せる:
  `_open_panel(panel, title)`（画像書き出し・圧縮・バッチ）、`_open_section(key, title)`（ページ編集パネルの中の 1 項目）。
  `PageEditPanel.show_section(key)` の key は insert / split / halve / blank / trim / number / watermark / label / redact / ink / impose
  と、まとめて出す ops_all / finish_all。保存のボタン（プレビュー・新しい PDF として保存・キャンセル）は書き足し系の項目のときだけ出る。
- リボンの命令: 分割まわりは `halve`（ページを分ける）・`split`（分割）に統合し、`blank`（白紙を探す）・`trim`（トリミング）を追加した。

---

## v0.8（2026-12-22）: 図形・文字・画像の書き込み

設計は [PLAN_v0.8.md](PLAN_v0.8.md)。

### core/shapes.py

```python
RECT, ROUND, ELLIPSE, TRIANGLE, LINE, ARROW, IMAGE
ImageBlob(key, data, width, height, jpeg)          # 同じ key は PDF 内で 1 つを共有
Shape(kind, box, line, line_width, fill, text, text_color, text_size, align, valign, image)
Mark = Stroke | Shape
load_image_blob(path | PIL.Image) -> ImageBlob
render_text(shape, box_w_pt, box_h_pt, page_w_pt, px_per_pt=4.0) -> PIL.Image
text_height(shape, box_w_pt, page_w_pt) -> float
hit_test(shape, x, y, aspect=1.0, tol=0.008) -> bool
draw_marks(writer, page, marks)
```

`box` はページに対する割合、`line_width` と `text_size` はページ幅に対する割合。
`prepare_pages` / `write_pages` の `inks` は `dict[int, Sequence[Mark]]` になった（引数名は同じ）。

### UI

- `ui/shape_tools.py`: `ShapeController`（置く・選択・ドラッグ・文字入力・コピー/貼り付け）と `ShapeStyleBar`。
- `ViewerWidget`: `start_place(kind | "text")` / `insert_image(blob)` / `set_marks(ref, marks)`（履歴に 1 手）/
  `finish_editing()`。保存・タブ切替の前に `finish_editing()` を呼ぶ。
- `MainWindow.save_dialog` は書き込みも含めて保存する。
- リボン: `ins_text` / `ins_shape` / `ins_image`。保存済みの並びは `upgrade_layout()` が一度だけ直す（設定 `ribbon_layout_rev`）。

---

## 配色・タイトルバー・オプション

- `ui/theme.py`: `apply_theme(app, mode="dark")` / `set_mode(app, mode)` / `mode()` / `color(name)` / `set_tone(widget, tone)` / `saved_mode(settings)`。
  配色は `PALETTES["dark" | "light"]`、設定キーは `theme_mode`。部品は色を直接持たず、動的プロパティ
  `tone`（muted / error / ok / warn）と `role`（title / primary / hline / vsep）で指定する。
- `ui/titlebar.py`: `apply(window, dark=, caption=, text=)`（Windows の DWM。ほかの OS では何もしない）。
- `MainWindow.options_btn`（右上の歯車）/ `set_theme_mode(mode)`。`thumb_size`・`tab_position`・`ribbon_customize` は
  オプションへ移した（命令は残り、「リボンの編集」で並べ直せる）。
- 「パネルを表示／隠す」ボタンと命令 `side` は廃止。`MainWindow.act_side` は開閉状態（Ctrl+B・パネルの ✕）として残る。

---

## 開いたファイルの履歴

- `utils/recent.py`: `add(entries, path, when=None)` / `dumps` / `loads`。設定キーは `recent_files`、50 件まで。
- `ui/history_drawer.py`: `HistoryDrawer(window)` — `open_drawer(entries)` / `close_drawer()` / `is_open` / `file_chosen(Path)`。
- `MainWindow.show_history()` / `open_recent(path)`。リボンの命令は `history`（Ctrl+H）。

---

## 空の状態・続きから再開・知らせ・圧縮の比較

- `ui/empty_state.py`: `EmptyState(host)` — `set_recent(paths)` / `open_requested` / `file_chosen(Path)`。
- `ui/toast.py`: `Toast(window)` — `show_message(text, actions=[(ラベル, 関数)], tag="")` / `dismiss()`。
  `MainWindow.notify_saved(path)` は保存の知らせ。`tag="undo"` は次の編集・タブ切り替えで消える。
- `MainWindow.save_state()`（終了時に呼ぶ）/ `restore_window()` / `restore_tabs(extra)`（`__main__` が起動時に呼ぶ）。
  設定キーは `window_geometry` と `last_session`。`DocumentSession.saved_path` を足した。
- `ui/compare_dialog.py`: `CompareDialog(count, request, before_note, after_note, parent)` / `CompareView`。
