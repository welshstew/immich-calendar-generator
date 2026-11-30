"""Several people born on the same day: captions, day squares, ordering, both layouts."""
import datetime as dt
import re

from immichcal.builder import month_birthdays
from immichcal.dates import birthday_in
from immichcal.render import birthday_caption, day_cell_birthdays, render, short_names
from immichcal.render_double import render_double

YEAR = 2027


def person(pid, name, born):
    return {"id": pid, "name": name, "born": dt.date.fromisoformat(born)}


TWINS = [person("t1", "Tom Ward", "2018-06-14"), person("t2", "Jess Ward", "2018-06-14")]
TRIO = [person("a", "Sam Kerr", "1990-06-14"), person("b", "Sam Lowe", "1985-06-14"),
        person("c", "Ana Diaz", "2001-06-14")]
FACES = {p["id"]: f"data:image/jpeg;base64,{p['id']}" for p in TWINS + TRIO}


def bds(people):
    return sorted(((birthday_in(YEAR, p["born"]), p) for p in people), key=lambda x: x[0])


# --------------------------------------------------------------------------- captions
def test_twins_share_one_phrase():
    assert birthday_caption(YEAR, bds(TWINS), True) == \
        "Happy birthday <b>Tom Ward</b> and <b>Jess Ward</b> turn 9 on the 14th"


def test_same_day_different_ages_named_once_per_day():
    cap = birthday_caption(YEAR, bds(TRIO[:2]), True)
    assert cap == "Happy birthday <b>Sam Kerr</b> turns 37 and <b>Sam Lowe</b> turns 42 on the 14th"
    assert cap.count("14th") == 1


def test_days_separated_by_semicolons_when_a_day_is_shared():
    later = person("z", "Zoe Ray", "1999-06-22")
    cap = birthday_caption(YEAR, bds(TWINS + [later]), True)
    assert cap == ("Happy birthday <b>Tom Ward</b> and <b>Jess Ward</b> turn 9 on the 14th; "
                   "<b>Zoe Ray</b> turns 28 on the 22nd")


def test_without_ages_and_unchanged_for_single_birthdays():
    assert birthday_caption(YEAR, bds(TWINS), False) == \
        "Happy birthday <b>Tom Ward</b> and <b>Jess Ward</b> on the 14th"
    one = [person("x", "Alice Smith", "1985-03-14"), person("y", "Bob Smith", "1987-03-22")]
    assert birthday_caption(YEAR, bds(one), True) == \
        "Happy birthday <b>Alice Smith</b> turns 42 on the 14th and <b>Bob Smith</b> turns 40 on the 22nd"


def test_leap_day_person_joins_28_february():
    leap = person("l", "Leo Park", "2000-02-29")
    feb = person("f", "Fay Park", "1998-02-28")
    assert birthday_caption(YEAR, bds([leap, feb]), True) == \
        "Happy birthday <b>Leo Park</b> turns 27 and <b>Fay Park</b> turns 29 on the 28th"


# --------------------------------------------------------------------------- day squares
def test_short_names_disambiguate_clashing_first_names():
    assert short_names(TRIO) == ["Sam K.", "Sam L.", "Ana"]
    assert short_names(TWINS) == ["Tom", "Jess"]
    assert short_names([person("m", "Madonna", "1958-08-16")]) == ["Madonna"]


def test_two_three_and_many_people_in_one_square():
    two = day_cell_birthdays(TWINS, FACES)
    assert "class='faces many'" in two and "Tom &amp; Jess" in two

    three = day_cell_birthdays(TRIO, FACES)
    assert "class='faces crowd'" in three and three.count("<img") == 3
    assert "Sam K., Sam L. &amp; Ana" in three and "class='who small'" in three

    five = TWINS + TRIO
    many = day_cell_birthdays(five, FACES)
    assert many.count("<img") == 2 and "<span class='more'>+3</span>" in many
    assert ">5 birthdays<" in many
    assert "title='Tom Ward, Jess Ward, Sam Kerr, Sam Lowe, Ana Diaz'" in many


def test_people_without_a_face_still_get_named():
    cell = day_cell_birthdays(TWINS, {"t1": FACES["t1"]})
    assert cell.count("<img") == 1 and "class='faces'" in cell and "Tom &amp; Jess" in cell


def test_same_day_order_is_stable_by_name():
    people = {p["id"]: p for p in reversed(TRIO)}
    assert [p["name"] for _, p in month_birthdays(YEAR, people, 6)] == ["Ana Diaz", "Sam Kerr", "Sam Lowe"]


# --------------------------------------------------------------------------- whole documents
def months_with(people):
    return {m: {"photos": [], "birthdays": month_birthdays(YEAR, {p["id"]: p for p in people}, m)}
            for m in range(1, 13)}


def square(html, day):
    """Contents of the June day square for `day` (June is the 6th month page)."""
    june = html.split("<h1>June</h1>")[1].split("</section>")[0]
    return re.search(rf"<span class='n'>{day}</span>(.*?)(?=<div class='day)", june, re.S).group(1)


def test_a4_and_double_layouts_show_everyone():
    people = TWINS + TRIO
    by_id = {p["id"]: p for p in people}
    for doc in (render(YEAR, "Us", months_with(people), by_id, FACES, True, True, True),
                render_double(YEAR, "Us", months_with(people), by_id, FACES, True, True, True)):
        cell = square(doc, 14)
        assert "<span class='more'>+3</span>" in cell and ">5 birthdays<" in cell
        june = doc.split("<h1>June</h1>")[1].split("</section>")[0]
        assert "turn 9" in june and june.count("on the 14th") == 1
        cover = doc.split("</section>")[0]
        assert all(f"data-person='{p['id']}'" in cover for p in people)  # cover still shows all five
