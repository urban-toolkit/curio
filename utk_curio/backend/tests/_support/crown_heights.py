"""The Crown Heights example's four days and its table of the months, shared
by the CPU reference (``test_scripts/test_bedford_shadow_example.py``, exact
rays in shapely over the example's own buildings, ground and sun) and the
dashboard e2e (``test_frontend/test_crown_heights_dashboard_e2e.py``, the
example's Measure Shade nodes on a graphics card), so the graphics card has to
give what the exact rays do.

A day's row holds its window as the day's plot shows it, the time the window
counts, and the exact minutes in shadow on Block 1259's open ground that day,
which the year's plot draws. A month's row holds the table's text and the
exact figures before rounding.
"""

SPRING = {
    "Day": "Spring equinox",
    "Date": "2027-03-20",
    "From": "8:30 AM EDT",
    "To": "5:38 PM EDT",
    "Time counted": "9 h 8 min",
    "Without the proposed building": 277.54,
    "With the proposed building": 277.54,
    # Nor at the equinoxes: only in winter is the sun low enough.
    "Added": 0.0,
}

WINTER = {
    "Day": "Winter solstice",
    "Date": "2027-12-21",
    "From": "8:46 AM EST",
    "To": "3:01 PM EST",
    "Time counted": "6 h 15 min",
    "Without the proposed building": 232.94,
    "With the proposed building": 258.71,
    "Added": 25.77,
}

SUMMER = {
    "Day": "Summer solstice",
    "Date": "2027-06-21",
    "From": "6:55 AM EDT",
    "To": "7:00 PM EDT",
    "Time counted": "12 h 5 min",
    "Without the proposed building": 337.49,
    "With the proposed building": 337.49,
    # The proposed building's shadow never reaches the block in summer.
    "Added": 0.0,
}

FALL = {
    "Day": "Fall equinox",
    "Date": "2027-09-23",
    "From": "8:14 AM EDT",
    "To": "5:22 PM EDT",
    "Time counted": "9 h 7 min",
    "Without the proposed building": 277.5,
    "With the proposed building": 277.5,
    "Added": 0.0,
}

#: The four days in the order the Day radio lists them.
FOUR_DAYS = (SPRING, SUMMER, FALL, WINTER)

#: A day's three durations.
DURATIONS = ("Without the proposed building", "With the proposed building", "Added")

#: The table's second column.
MONTH_HEADER = "Shade added per day (average ± standard deviation)"


def _month(name: str, shown: str, average: float, sd: float) -> dict:
    return {"Month": name, MONTH_HEADER: shown, "average": average, "sd": sd}


#: The table of the months: the shade the proposed building adds to Block
#: 1259's open ground a day, each month's average over its days and their
#: standard deviation, in minutes. Only from November to February does its
#: shadow reach the block, and in October on a few days.
MONTHS = (
    _month("January", "20 ± 4 min", 20.37, 3.67),
    _month("February", "2 ± 3 min", 2.42, 2.61),
    _month("March", "0 ± 0 min", 0.0, 0.0),
    _month("April", "0 ± 0 min", 0.0, 0.0),
    _month("May", "0 ± 0 min", 0.0, 0.0),
    _month("June", "0 ± 0 min", 0.0, 0.0),
    _month("July", "0 ± 0 min", 0.0, 0.0),
    _month("August", "0 ± 0 min", 0.0, 0.0),
    _month("September", "0 ± 0 min", 0.0, 0.0),
    _month("October", "1 ± 1 min", 0.53, 0.85),
    _month("November", "14 ± 7 min", 14.45, 6.66),
    _month("December", "25 ± 1 min", 25.0, 0.86),
)

#: Block 1259's open ground, in square meters: the 1 m cells in its outline
#: whose middles no roof covers.
OPEN_GROUND_M2 = 5201

#: How far the graphics card's open ground may sit from that: a cell whose
#: middle lies on the edge of a roof can fall on either side of it.
OPEN_GROUND_TOLERANCE_M2 = 8

#: How far the graphics card's minutes may sit from the exact ones. It looks at
#: the city from the sun, in pictures of 1,024 texels a side here, and takes a
#: place for lit when what hides it is less than a meter nearer to the sun, so
#: the foot of a wall is lit a little too long. On an M1 the four days sit 0.08
#: to 0.36 min from the exact ones.
TOLERANCE_MIN = 1.0

#: How far the graphics card's figure for a month may sit from the exact one
#: before the table rounds it. The day's error is nearly the same with the
#: proposed building and without it, so what it adds is closer: on an M1 no
#: month's average or deviation is more than 0.003 min off. October's average,
#: 0.53, sits 0.03 min from the edge between "0" and "1", so the table may show
#: either.
MONTH_TOLERANCE_MIN = 0.25


def minutes(text: str) -> float:
    """A duration as the example writes it ("3 h 55 min", "4 h", "26 min"), in
    minutes."""
    total = 0.0
    words = text.split()
    for number, unit in zip(words[::2], words[1::2]):
        total += float(number) * (60 if unit == "h" else 1)
    return total


def average_and_sd(text: str) -> tuple[int, int]:
    """A month's cell as the table shows it ("20 ± 4 min"): its average and
    standard deviation, in whole minutes."""
    average, plus_minus, sd, unit = text.split()
    assert plus_minus == "±" and unit == "min", text
    return int(average), int(sd)
