"""How later looks at a page change what the first reading brought."""

import cv2
import numpy as np
import pytest

from app.vision.prompts import ReadField, ReadTable, table_cells
from app.vision.scan import read_entry
from tests.scans import entry, line, picture, placement, same_box, scan_of, texts

# --- the first reading --------------------------------------------------------------------------


def test_repeated_and_missing_ids_become_unique():
    scan = scan_of(
        *(
            entry(n, (0, 30 * i, 50, 30 * i + 20), t)
            for i, (n, t) in enumerate(zip([1, 1, 0, -4, 2], "abcde", strict=True))
        ),
        fields=[{"key": "k", "label_ids": [1], "value_ids": [2, 0, 77]}],
    )
    ids = [one.id for one in scan.lines]
    assert len(set(ids)) == 5
    assert min(ids) > 0
    assert (ids[0], ids[4]) == (1, 2)  # the first owner of an id keeps it, so fields stay right
    assert (scan.fields[0].label_ids, scan.fields[0].value_ids) == ([1], [2])


def test_lines_returned_as_one_entry_are_separated():
    scan = scan_of(
        entry(1, (0, 0, 90, 20), "Consignee:"),
        entry(2, (100, 0, 300, 60), "ACME Ltd\nHouse 5\n\nDhaka", cell="1.2.3"),
        entry(3, (0, 80, 90, 100), "Date"),
        entry(4, (0, 120, 90), "box is unusable"),
        fields=[{"key": "consignee", "label_ids": [1], "value_ids": [2]}],
    )
    assert [(one.text, one.box, one.cell) for one in scan.lines[1:4]] == [
        ("ACME Ltd", (100, 0, 300, 20), (1, 2, 3)),
        ("House 5", (100, 20, 300, 40), (1, 2, 3)),
        ("Dhaka", (100, 40, 300, 60), (1, 2, 3)),
    ]
    assert scan.fields[0].value_ids == [one.id for one in scan.lines[1:4]]
    assert len(scan.lines) == 5


@pytest.mark.parametrize(
    ("angle", "first"),
    [(0, (0, 0, 40, 30)), (90, (20, 0, 40, 60)), (180, (0, 30, 40, 60)), (270, (0, 0, 20, 60))],
)
def test_first_of_several_turned_lines_is_where_reading_starts(angle, first):
    rows = read_entry(entry(1, (0, 0, 40, 60), "one\ntwo", angle=angle), same_box)
    assert [row.text for row in rows] == ["one", "two"]
    assert rows[0].model_box == first


def test_words_of_a_logo_are_not_repeated_as_lines():
    scan = scan_of(
        entry(1, (90, 80, 200, 120), "ACME"),
        entry(2, (90, 125, 200, 140), "Since 1970"),
        entry(3, (90, 160, 300, 180), "House 5"),
        pictures=[picture((80, 70, 220, 150), text="ACME\nSINCE 1970")],
        fields=[{"key": "seller", "label_ids": [], "value_ids": [1]}],
    )
    assert texts(scan) == ["ACME", "House 5"]  # a field needs the first one


# --- what a second look adds --------------------------------------------------------------------


@pytest.mark.parametrize(
    ("lost", "printed"),
    [
        ("1,200", "1,300"),
        ("MSKU 908175-2", "MSKU 908171-0"),
        ("28/12/2026", "26/12/2026"),
        ("INV-1O42", "INV-1042"),
    ],
)
def test_similar_numbers_are_never_exchanged(lost, printed):
    scan = scan_of(entry(1, (500, 900, 600, 920), lost), lost=[lost])
    assert scan.add([line(0, (100, 100, 200, 120), printed)]) == 1
    assert sorted(texts(scan)) == sorted([lost, printed])
    assert next(one for one in scan.lines if one.text == printed).box == (100, 100, 200, 120)


def test_line_read_again_at_its_real_place_is_not_doubled():
    scan = scan_of(
        entry(1, (10, 10, 90, 30), "Total:"),
        entry(2, (500, 900, 600, 920), "11,039. 30", cell="1.2.2"),
        lost=["11,039. 30"],
    )
    assert scan.add([line(0, (120, 10, 220, 30), "11,039.30")]) == 1
    assert texts(scan) == ["Total:", "11,039.30"]  # with the text of the closer look
    moved = scan.lines[1]
    assert (moved.id, moved.cell, moved.found, moved.box) == (2, (1, 2, 2), True, (120, 10, 220, 30))
    assert not scan.changed


def test_closest_of_several_equal_lost_lines_is_used():
    scan = scan_of(
        entry(1, (400, 100, 450, 120), "15.00", cell="1.1.1"),
        entry(2, (400, 500, 450, 520), "15.00", cell="1.9.1"),
        lost=["15.00"],
    )
    scan.add([line(0, (420, 510, 470, 530), "15.00")])
    assert [one.found for one in scan.lines] == [False, True]


def test_line_on_ink_that_is_explained_already_is_ignored():
    scan = scan_of(entry(1, (10, 10, 200, 30), "Invoice No: 42"))
    assert scan.add([line(0, (12, 11, 100, 29), "Invoice No:")]) == 0
    assert scan.add([line(0, (12, 18, 20, 20), "-")]) == 0
    assert len(scan.lines) == 1


def test_line_that_was_read_only_in_part_is_completed():
    scan = scan_of(entry(1, (10, 10, 70, 30), "Gross"), entry(2, (180, 10, 220, 30), "kg"))
    assert scan.add([line(0, (10, 10, 222, 30), "Gross weight in kg")]) == 1
    assert texts(scan) == ["Gross weight in kg"]
    assert scan.lines[0].id == 1


@pytest.mark.parametrize("angle", [315, 0])
def test_watermark_does_not_hide_missed_text(angle):
    box = (100, 400, 700, 560)  # before rotation
    scan = scan_of(
        entry(1, (0, 0, 800, 900), "DRAFT", angle=angle), entry(2, (300, 460, 420, 480), "Total USD")
    )
    scan.lines[0].placement = placement(box)
    assert scan.add([line(0, (500, 460, 600, 480), "11,039.30")]) == 1
    assert "11,039.30" in texts(scan)
    scan.unexplained()
    covered, watermarks = scan.analysis.asked_uncovered
    assert watermarks == [(box, float(angle))]
    assert len(covered) == 2


def test_slanted_text_explains_only_the_ink_it_covers():
    scan = scan_of(entry(1, (100, 100, 500, 500), "Handle with care", angle=45))
    scan.lines[0].placement = placement((150, 290, 450, 310))
    assert scan.add([line(0, (120, 420, 240, 440), "Shipper")]) == 1  # in the empty corner of its box
    scan.unexplained()
    covered, _ = scan.analysis.asked_uncovered
    assert sum((b[2] - b[0]) * (b[3] - b[1]) for b in covered[1:]) < 60_000
    assert max(b[2] - b[0] for b in covered) < 130


def test_new_lines_stand_where_they_are_read():
    scan = scan_of(
        entry(1, (10, 10, 90, 30), "Invoice No:"),
        entry(2, (10, 40, 90, 60), "Date:"),
        entry(3, (100, 40, 190, 60), "25/12/2026"),
        entry(4, (10, 100, 60, 120), "Item", cell="1.1.1"),
        entry(5, (300, 100, 380, 120), "Amount", cell="1.1.3"),
        entry(6, (10, 130, 60, 150), "Bolts", cell="1.2.1"),
        entry(7, (400, 200, 560, 220), "ACME Ltd"),
        entry(8, (400, 250, 560, 270), "Dhaka 1212"),
    )
    scan.add(
        [
            line(0, (100, 10, 180, 30), "INV-7"),
            line(0, (330, 130, 380, 150), "15.00"),
            line(0, (400, 225, 560, 245), "House 5"),
            line(0, (180, 100, 220, 120), "Qty"),
        ]
    )
    assert texts(scan) == [
        "Invoice No:", "INV-7", "Date:", "25/12/2026", "Item", "Qty", "Amount", "Bolts", "15.00",
        "ACME Ltd", "House 5", "Dhaka 1212",
    ]  # fmt: skip
    assert scan.changed


def test_new_line_never_splits_a_row():
    known = [(1, 10, "Total USD"), (2, 200, "11,039.30"), (3, 400, "EUR")]
    rows = scan_of(*(entry(n, (x, 100, x + 90, 120), t) for n, x, t in known))
    for x, y, text in ((10, 300, "Thank you"), (200, 60, "Amount"), (200, 140, "net")):
        rows.add([line(0, (x, y, x + 90, y + 20), text)])
    assert texts(rows) == ["Amount", "Total USD", "11,039.30", "EUR", "net", "Thank you"]

    # Two columns, each read from top to bottom.
    left, right = ["Shipper", "ACME", "Dhaka"], ["Consignee", "Rahim", "Hamburg"]
    boxes = [(x, 100 + 30 * n, x + 90, 120 + 30 * n) for x in (10, 400) for n in range(3)]
    columns = scan_of(*(entry(n, b, t) for n, (b, t) in enumerate(zip(boxes, left + right, strict=True), 1)))
    columns.add([line(0, (10, 190, 100, 210), "BD"), line(0, (400, 190, 490, 210), "DE")])
    assert texts(columns) == [*left, "BD", *right, "DE"]


def test_an_id_is_never_used_for_a_second_line():
    scan = scan_of(
        entry(1, (10, 10, 90, 30), "Total"),
        entry(5, (12, 11, 88, 29), "Total"),
        fields=[
            {"key": "total", "label_ids": [], "value_ids": [5]},
            {"key": "vessel", "label_ids": [], "value_ids": [6]},
        ],
    )
    scan.apply_check([entry(5, (12, 11, 88, 29), ""), entry(0, (10, 300, 200, 320), "Thank you")], same_box)
    assert texts(scan) == ["Total", "Thank you"]
    assert scan.lines[1].id not in {5, *(n for f in scan.fields for n in f.value_ids)}


# --- the check ----------------------------------------------------------------------------------


def test_check_corrects_removes_and_adds():
    scan = scan_of(
        entry(1, (10, 10, 200, 30), "MSKU 908110-5"),
        entry(2, (10, 50, 100, 70), "Total"),
        entry(3, (11, 51, 99, 69), "Total"),
        entry(4, (10, 90, 100, 110), "UNPAID"),
        entry(5, (400, 500, 500, 520), "never printed"),
        lost=["never printed"],
    )
    scan.apply_check(
        [
            entry(1, (0, 0, 1, 1), "MSKU 908170-5"),
            entry(3, (0, 0, 1, 1), ""),
            entry(3, (0, 0, 1, 1), ""),  # said twice
            entry(4, (0, 0, 1, 1), ""),  # but its ink is there
            entry(5, (0, 0, 1, 1), ""),
            entry(0, (10, 130, 100, 150), "Page 1"),
        ],
        same_box,
    )
    assert texts(scan) == ["MSKU 908170-5", "Total", "UNPAID", "Page 1"]
    assert [one.unsure for one in scan.lines] == [False, False, True, False]
    assert scan.lines[0].box == (10, 10, 200, 30)


def test_check_with_the_wrong_id_does_not_destroy_a_line():
    scan = scan_of(entry(1, (10, 10, 200, 30), "ACME LOGISTICS LTD"))
    scan.apply_check([entry(1, (400, 700, 520, 720), "Total 11,039.30")], same_box)
    assert texts(scan) == ["ACME LOGISTICS LTD", "Total 11,039.30"]


def test_check_can_split_an_entry():
    scan = scan_of(entry(1, (10, 10, 220, 30), "Invoice No: INV-1042"))
    scan.apply_check(
        [entry(1, (10, 10, 110, 30), "Invoice No:"), entry(1, (120, 10, 220, 30), "INV-1042")], same_box
    )
    assert [(one.text, one.box) for one in scan.lines] == [
        ("Invoice No:", (10, 10, 110, 30)),
        ("INV-1042", (120, 10, 220, 30)),
    ]


def test_entirely_different_correction_at_the_same_place_is_marked():
    scan = scan_of(entry(1, (10, 10, 200, 30), "xqzz//w"))
    scan.apply_check([entry(1, (12, 12, 198, 30), "Rahim & Sons")], same_box)
    assert (texts(scan), scan.lines[0].confidence) == (["Rahim & Sons"], 0.5)


def test_text_without_ink_is_kept_and_marked_unless_it_is_known():
    scan = scan_of(entry(1, (10, 10, 200, 30), "Total"), lost=["PAID", "total."])
    scan.analysis.lost.add("Total.")
    scan.apply_check(
        [entry(0, (300, 300, 380, 330), "PAID"), entry(0, (500, 500, 600, 520), "Total.")], same_box
    )
    assert [(one.text, one.confidence) for one in scan.lines] == [("Total", 0.98), ("PAID", 0.3)]


def test_check_adds_words_of_a_logo_to_the_logo_only():
    scan = scan_of(
        entry(1, (400, 10, 500, 30), "Invoice"),
        pictures=[
            picture((80, 70, 220, 150), text="ACME"),
            picture((400, 700, 600, 800), "stamp", "RECEIVED\n12 DEC 2025"),
        ],
    )
    scan.pictures[0].box, scan.pictures[1].box = (80, 70, 220, 150), (400, 700, 600, 800)
    scan.apply_check(
        [
            entry(0, (90, 80, 200, 120), "Acme"),
            entry(0, (90, 125, 200, 145), "Since 1970"),
            entry(0, (420, 720, 580, 740), "Received"),
            entry(0, (420, 750, 480, 770), "4,500.00"),
        ],
        same_box,
    )
    assert texts(scan) == ["Invoice", "4,500.00"]  # printed below the stamp
    assert [p.read.text for p in scan.pictures] == ["ACME\nSince 1970", "RECEIVED\n12 DEC 2025"]


# --- pictures -----------------------------------------------------------------------------------


def photo() -> np.ndarray:
    return np.random.default_rng(3).integers(40, 200, (1000, 800, 3), np.uint8)


LABELS = [entry(n, (100, 100 * n, 300, 100 * n + 30), f"label {n}") for n in range(1, 6)]
WHOLE = [picture((0, 0, 800, 1000), "photo")]


def test_photo_with_text_on_it_stays():
    assert len(scan_of(*LABELS, rgb=photo(), pictures=WHOLE).pictures) == 1


def test_page_listed_as_a_picture_is_dropped():
    page = np.full((1000, 800, 3), 255, np.uint8)
    cv2.rectangle(page, (50, 50), (750, 950), (0, 0, 0), 3)
    for one in LABELS:
        x0, y0, x1, y1 = map(int, one.box)
        page[y0:y1, x0:x1] = 60
    assert scan_of(*LABELS, rgb=page, pictures=WHOLE).pictures == []
    logo = [picture((0, 0, 800, 1000), "logo")]
    assert len(scan_of(*LABELS, rgb=page, pictures=logo).pictures) == 1


@pytest.mark.parametrize("inside", [(0, 0, 800, 1000), (0, 0, 800, 120), (300, 400, 500, 520)])
def test_outline_of_a_picture_follows_its_edges(inside):
    x0, y0, x1, y1 = inside
    page = np.full((1000, 800, 3), 255, np.uint8)
    page[y0:y1, x0:x1] = photo()[y0:y1, x0:x1]
    guess = (max(0, x0 - 9), max(0, y0 + 6), min(800, x1 + 7), min(1000, y1 + 9))
    scan = scan_of(rgb=page, pictures=[picture(guess, "photo")])
    assert scan.pictures[0].box == pytest.approx(inside, abs=1)


# --- fields and tables --------------------------------------------------------------------------


def test_table_rows_name_lines_by_id():
    rows = ["0|1|2", "3|4,9|5", "", "6||8", "3|777|"]  # an empty row, a repeated and an unknown line
    cells = table_cells(
        [ReadTable(rows=rows), ReadTable(rows=["7"]), ReadTable(rows=["10|11", "12|13"])], range(14)
    )
    assert {number: cell for number, cell in cells.items() if cell[0] == 1} == {
        0: (1, 1, 1), 1: (1, 1, 2), 2: (1, 1, 3), 3: (1, 2, 1), 4: (1, 2, 2), 9: (1, 2, 2), 5: (1, 2, 3),
        6: (1, 3, 1), 8: (1, 3, 3),
    }  # fmt: skip
    assert 7 not in cells
    assert cells[13] == (2, 2, 2)


def table() -> list:
    return [entry(n, (100 * (n % 2), 30 * n, 100 * (n % 2) + 50, 30 * n + 20), f"c{n}", cell=f"1.{n // 2 + 1}.{n % 2 + 1}")
            for n in range(1, 21)]  # fmt: skip


def test_tables_found_again_replace_the_old_ones():
    scan = scan_of(*table())
    scan.add([line(0, (300, 300, 350, 320), "late")])
    late = next(one for one in scan.lines if one.text == "late")
    rows = [f"{n}|{n + 1}|{late.id if n == 3 else ''}" for n in range(1, 20, 2)]
    assert scan.assign([ReadField(key="k", label_ids=[], value_ids=[late.id])], [ReadTable(rows=rows)])
    assert late.cell == (1, 2, 3)
    assert scan.fields[0].value_ids == [late.id]


def test_incomplete_new_tables_and_missing_fields_are_refused():
    scan = scan_of(*table(), fields=[{"key": "k", "label_ids": [], "value_ids": [1]}])
    before = [one.cell for one in scan.lines]
    assert not scan.assign([], [ReadTable(rows=["1|2", "3|4"])])
    assert [one.cell for one in scan.lines] == before
    assert scan.fields[0].value_ids == [1]
