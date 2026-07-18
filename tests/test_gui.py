"""GUI 状态回归测试（UX-01 / UX-02 / UX-05）。

只测状态逻辑，不进 mainloop；无显示环境（无头 CI）自动跳过。
"""
from pathlib import Path

import pytest
from PIL import Image

import mlc.config as config_mod


@pytest.fixture
def app(tmp_path, monkeypatch):
    # 重定向配置路径：测试绝不能读写用户的真实配置
    monkeypatch.setattr(config_mod, "CONFIG_DIR", tmp_path)
    monkeypatch.setattr(config_mod, "CONFIG_PATH", tmp_path / "config.json")
    monkeypatch.setattr(
        config_mod, "LEGACY_CONFIG_PATH", tmp_path / "legacy" / "config.json"
    )
    from mlc.gui.app import MlcApp

    application = None
    last_error: Exception | None = None
    for _ in range(3):  # 快速连续建销 Tk 根窗口偶发初始化失败：回收后重试
        try:
            application = MlcApp()
            break
        except Exception as e:
            last_error = e
            import gc

            gc.collect()
    if application is None:  # 无显示环境（无头 CI）或 Tk 持续不可用
        pytest.skip(f"无法创建 Tk 窗口: {last_error}")
    application.update_idletasks()
    yield application
    try:
        application.destroy()
    except Exception:
        pass
    # 立即在主线程回收 Tk 变量/图像：拖到后续测试时它们可能在后台线程
    # 触发的 GC 里析构，tkinter 的线程检查会抛 unraisable RuntimeError
    import gc

    gc.collect()


def _add_fake_pages(app, n=2):
    from mlc.gui.app import PageItem

    items = [PageItem(Path(f"fake_page_{i}.png")) for i in range(n)]
    app._append_items(items)
    return items


def test_listbox_does_not_export_selection(app):
    """UX-01 根因：Listbox 必须关闭 exportselection，
    否则修改任何 Combobox 都会把页面选择清空。"""
    assert int(app.listbox.cget("exportselection")) == 0


def test_selected_item_survives_selection_loss(app):
    """UX-01 兜底：即使 Listbox 选择被外因清掉，当前页也不丢。"""
    items = _add_fake_pages(app)
    app.listbox.selection_clear(0, "end")  # 模拟控件间选择竞争清掉选择
    assert app._selected_item() == items[0]
    assert app.listbox.curselection() == (0,)  # 高亮被顺手恢复


def test_rebuild_ui_keeps_page_and_show_boxes(app):
    """UX-01/UX-05：切换界面语言重建控件后，当前页与检测框开关保留。"""
    items = _add_fake_pages(app, n=3)
    app.listbox.selection_clear(0, "end")
    app.listbox.selection_set(2)
    app._on_page_select()
    app.show_boxes.set(False)
    app._on_show_boxes_toggle()

    app._rebuild_ui()

    assert app._selected_item() == items[2]
    assert app.show_boxes.get() is False


def test_remove_selected_page(app):
    """删除当前页：列表、结果与缓存同步清理，选择落到相邻页。"""
    from mlc.core.types import PageResult

    items = _add_fake_pages(app, n=3)
    with app._cache_lock:
        app._orig_cache[items[1]] = Image.new("RGB", (10, 10))
    app._store_result(items[1], Image.new("RGB", (10, 10)), PageResult(10, 10, "ja", "zh", ()), app._config_signature())
    app.listbox.selection_clear(0, "end")
    app.listbox.selection_set(1)
    app._on_page_select()

    app._remove_selected()

    assert [it.label for it in app.items] == [items[0].label, items[2].label]
    assert app.listbox.size() == 2
    assert items[1] not in app.results
    with app._cache_lock:
        assert items[1] not in app._orig_cache
    assert app._selected_item() == items[2]  # 选择落到原位置的下一页

    app._remove_selected()
    app._remove_selected()
    assert app.items == [] and app._selected_item() is None  # 删空不崩溃


def test_font_scale_in_config_roundtrip(app):
    """字号缩放下拉参与配置收集与结果签名。"""
    labels = dict(zip(app.fontscale_combo["values"], app.fontscale_combo["values"]))
    assert "100%" in labels
    sig_before = app._config_signature()
    app.fontscale_combo.set("120%")
    assert float(app.fontscale_combo.code) == 1.2
    assert app._collect_config().font_scale == 1.2
    assert app._config_signature() != sig_before  # 缩放变化让旧译图判定过期


def test_stale_result_not_shown_after_setting_change(app):
    """UX-02：改动影响输出的设置后，旧译图立即撤下；改回设置即恢复。"""
    from mlc.core.types import PageResult

    items = _add_fake_pages(app, n=1)
    item = items[0]
    orig = Image.new("RGB", (60, 60), "white")
    with app._cache_lock:
        app._orig_cache[item] = orig  # 预置原图缓存，让刷新走完整显示路径

    out_img = Image.new("RGB", (60, 60), "red")
    result = PageResult(60, 60, "ja", "zh", ())
    sig = app._config_signature()
    app._store_result(item, out_img, result, sig)
    app._refresh_preview()
    assert app.canvas_dst._pil is out_img  # 签名一致：译图正常展示

    # 改目标语言 → 签名变化 → 旧译图必须撤下
    old_label = app.target_combo.get()
    labels = list(app.target_combo["values"])
    app.target_combo.set(next(v for v in labels if v != old_label))
    app._on_setting_change()
    assert app.canvas_dst._pil is None

    # 改回原设置 → 缓存的结果立即恢复展示
    app.target_combo.set(old_label)
    app._on_setting_change()
    assert app.canvas_dst._pil is out_img
