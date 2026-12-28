"""屏幕读取：RapidOCR 坐标重排（阅读顺序）。

真实电脑屏幕普遍是多栏布局，只按 y 排序会把三栏文字串着念。这里锁住三层
启发式的行为：全宽块前置 → 主列优先 → 列内 y 主序、行内 x 主序，并保证不丢字。
"""
from __future__ import annotations

from routes import vision

WIDTH = 1600


def _box(x0: float, y0: float, x1: float, y1: float):
    return [[x0, y0], [x1, y0], [x1, y1], [x0, y1]]


def _item(x0: float, y0: float, x1: float, y1: float, text: str):
    return [_box(x0, y0, x1, y1), text, 0.9]


def _order(items, width=WIDTH):
    return vision._sort_ocr_by_reading_order(items, image_width=width)


def test_single_column_keeps_top_to_bottom():
    """单栏文档（聊天、设置页）应退回纯纵向顺序，与旧行为一致。"""
    items = [
        _item(300, 300, 1200, 320, "第三行"),
        _item(300, 100, 1200, 120, "第一行"),
        _item(300, 200, 1200, 220, "第二行"),
    ]
    assert _order(items) == ["第一行", "第二行", "第三行"]


def test_three_column_puts_main_column_first():
    """左导航 + 主内容 + 右栏：主内容（又宽又密）先念，其余按左→右。"""
    items = [
        _item(0, 100, 250, 120, "左1"),
        _item(0, 150, 250, 170, "左2"),
        _item(0, 200, 250, 220, "左3"),
        _item(400, 110, 1200, 130, "主1"),
        _item(400, 160, 1200, 180, "主2"),
        _item(400, 210, 1200, 230, "主3"),
        _item(400, 260, 1200, 280, "主4"),
        _item(1350, 120, 1550, 140, "右1"),
        _item(1350, 170, 1550, 190, "右2"),
    ]
    assert _order(items) == [
        "主1", "主2", "主3", "主4",
        "左1", "左2", "左3",
        "右1", "右2",
    ]


def test_wide_header_read_first():
    """通栏标题栏应先念，再念正文。"""
    items = [
        _item(400, 200, 1200, 220, "正文一"),
        _item(400, 260, 1200, 280, "正文二"),
        _item(0, 40, 1600, 70, "通栏标题"),
        _item(400, 320, 1200, 340, "正文三"),
    ]
    assert _order(items) == ["通栏标题", "正文一", "正文二", "正文三"]


def test_same_row_left_to_right():
    assert _order([
        _item(900, 100, 1200, 120, "右边"),
        _item(100, 100, 400, 120, "左边"),
        _item(500, 100, 800, 120, "中间"),
    ]) == ["左边", "中间", "右边"]


def test_empty_and_none_return_empty():
    assert _order([]) == []
    assert vision._sort_ocr_by_reading_order(None) == []


def test_single_item():
    assert _order([_item(10, 10, 50, 30, "只有一项")]) == ["只有一项"]


def test_item_without_coordinates_is_kept():
    """检测框异常时不能丢字，只把它放到最后。"""
    assert vision._sort_ocr_by_reading_order([["bad-box", "无坐标文字", 0.9]]) == [
        "无坐标文字"
    ]


def test_no_text_dropped_in_mixed_layout():
    """重排只改顺序，不改文字集合。"""
    items = [
        _item(0, 100, 250, 120, "左"),
        _item(400, 110, 1200, 130, "主"),
        _item(1350, 120, 1550, 140, "右"),
        ["bad-box", "坏框", 0.9],
    ]
    got = _order(items)
    assert sorted(got) == sorted(["左", "主", "右", "坏框"])
