"""Real-world check (network): two NumPy majors, one program. Run with: pytest -m network"""

import pytest

from isora import Session
from isora.matrix import find_interpreter

pytestmark = pytest.mark.network


def test_numpy_1_and_2_side_by_side(tmp_path):
    py = find_interpreter("3.12")
    if py is None:
        pytest.skip("needs a Python 3.12 interpreter (1.26.4 has no wheels for 3.13+)")
    with Session(authorize_install=True, python=py, cache_dir=tmp_path) as s:
        old = s.load("numpy==1.26.4", module="numpy")
        new = s.load("numpy==2.2.0", module="numpy")
        assert (old.__version__, new.__version__) == ("1.26.4", "2.2.0")
        assert old.arange(10).sum() == new.arange(10).sum() == 45
        arr = new.linspace(0.0, 1.0, 5)
        assert arr.tolist() == [0.0, 0.25, 0.5, 0.75, 1.0]
        assert len({w.pid for w in s.workers().values()}) == 2
