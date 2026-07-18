import dataclasses

import pytest

from mlc.core.types import Box, PageResult, TextRegion


def test_box_properties():
    b = Box(10, 20, 30, 40)
    assert (b.x2, b.y2) == (40, 60)
    assert b.area == 1200
    assert b.center == (25.0, 40.0)


def test_box_expand_clamps_to_bounds():
    b = Box(5, 5, 10, 10).expand(10, bound_w=20, bound_h=18)
    assert (b.x, b.y) == (0, 0)
    assert (b.x2, b.y2) == (20, 18)


def test_box_union_and_intersects():
    a, b = Box(0, 0, 10, 10), Box(20, 0, 10, 10)
    assert not a.intersects(b)
    assert a.intersects(b, gap=10)  # 间距 10 以内算相邻
    u = a.union(b)
    assert (u.x, u.y, u.w, u.h) == (0, 0, 30, 10)


def test_box_scale():
    b = Box(10, 10, 20, 20).scale(0.5)
    assert (b.x, b.y, b.w, b.h) == (5, 5, 10, 10)


def test_region_is_immutable():
    region = TextRegion(box=Box(0, 0, 5, 5), text="abc")
    with pytest.raises(dataclasses.FrozenInstanceError):
        region.text = "changed"
    updated = region.with_(translation="xyz")
    assert updated.translation == "xyz"
    assert region.translation is None  # 原对象不受影响（None=尚未翻译）


def test_page_result_to_dict():
    region = TextRegion(box=Box(1, 2, 3, 4), text="a", translation="b")
    result = PageResult(100, 200, "ja", "zh", (region,))
    data = result.to_dict()
    assert data["regions"][0]["box"] == {"x": 1, "y": 2, "w": 3, "h": 4}
    assert data["source_lang"] == "ja"
