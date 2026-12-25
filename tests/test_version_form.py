"""版番号は公開日の形（YY.MM.DD、同じ日の2回目からは -N）。"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from ci_release import VERSION_FORM  # noqa: E402
from pdftool.utils.updater import is_newer  # noqa: E402


def test_date_version_form():
    assert VERSION_FORM.fullmatch("26.12.25") and VERSION_FORM.fullmatch("27.01.05-2")
    assert not VERSION_FORM.fullmatch("0.8.4") and not VERSION_FORM.fullmatch("26.1.5")


def test_date_versions_are_newer_in_order():
    assert is_newer("v26.12.25", "0.8.3")                 # 以前の版からも自動更新できる
    assert is_newer("v26.12.25-2", "26.12.25")
    assert is_newer("v27.01.05", "26.12.25-2")
    assert not is_newer("v26.12.25", "26.12.25")
