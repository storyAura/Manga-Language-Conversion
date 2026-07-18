"""预览画布的视口数学（纯计算，不创建窗口）。"""
from mlc.gui.widgets import compute_viewport


def test_fit_centers_small_image():
    # 100x50 的图放进 400x300 画布，2 倍缩放：整图可见、水平垂直都居中
    crop, (dw, dh), (px, py), (ox, oy) = compute_viewport(100, 50, 400, 300, 2.0, 0, 0)
    assert crop == (0, 0, 100, 50)
    assert (dw, dh) == (200, 100)
    assert (px, py) == (100, 100)
    assert (ox, oy) == (0.0, 0.0)


def test_zoomed_viewport_crops_visible_part():
    # 1000x2000 的长图，4 倍放大，偏移到 (100, 500)
    crop, (dw, dh), (px, py), (ox, oy) = compute_viewport(
        1000, 2000, 400, 300, 4.0, 100, 500
    )
    assert (px, py) == (0, 0)
    assert crop[0] == 100 and crop[1] == 500
    assert crop[2] - crop[0] >= 100  # 视口宽 400/4=100 像素
    assert dw >= 400 and dh >= 300  # 渲染尺寸盖满画布


def test_offset_clamped_at_edges():
    # 偏移拖出边界会被钳回：最大 ox = iw - cw/scale
    _, _, _, (ox, oy) = compute_viewport(1000, 1000, 400, 400, 2.0, 99999, -50)
    assert ox == 1000 - 400 / 2.0
    assert oy == 0.0


def test_render_cost_bounded_by_canvas():
    # 关键性能属性：无论原图多大，裁剪框都不超过"画布/缩放"的视口大小
    crop, _, _, _ = compute_viewport(8000, 40000, 500, 400, 1.0, 3000, 20000)
    assert crop[2] - crop[0] <= 500 + 1
    assert crop[3] - crop[1] <= 400 + 1
