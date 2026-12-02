import itertools
import pytest
from retract.domain import Decision, Status, evaluate, digest

@pytest.mark.parametrize("a,b", list(itertools.product(Status, repeat=2)))
def test_and(a,b):
    expected = Status.INVALID if Status.INVALID in (a,b) else Status.UNKNOWN if Status.UNKNOWN in (a,b) else Status.VALID
    assert evaluate((("a","b"),), {"a": a,"b": b}) == expected

@pytest.mark.parametrize("a,b", list(itertools.product(Status, repeat=2)))
def test_or(a,b):
    expected = Status.VALID if Status.VALID in (a,b) else Status.UNKNOWN if Status.UNKNOWN in (a,b) else Status.INVALID
    assert evaluate((("a",),("b",)), {"a": a,"b": b}) == expected

def test_missing_and_canonical():
    assert evaluate((("missing",),), {}) == Status.UNKNOWN
    assert digest({"a":1,"b":2}) == digest({"b":2,"a":1})

@pytest.mark.parametrize("groups", [(), ((),), (("a","a"),)])
def test_invalid_groups(groups):
    with pytest.raises(ValueError):
        Decision("x", groups)
