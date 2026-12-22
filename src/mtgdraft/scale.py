"""The letter grade for a GIH win rate, shared by the terminal and card-reference/build_site.py.

A GIH win rate only means something against its own set and format: TRK's rated cards average 55% in
Premier Draft, HOB's 63% in best-of-three. So a card is graded by how many standard deviations (`z`)
it sits from the average rated card of the same 17Lands list. Five bands one sigma wide: A >= +1.5,
B >= +0.5, C within +/-0.5, D, and F <= -1.5. All but F are split into thirds for the +/-.
"""
import math

PREMIUM_Z = 0.5   # a "premium" card, wherever open colors are read: B- or better


def grade_scale(values):
    """(mean, standard deviation, count) of the win rates in `values`, or None when they can't be
    compared (fewer than two, or all the same). None entries are cards without a rate."""
    xs = [v for v in values if isinstance(v, (int, float))]
    if len(xs) < 2:
        return None
    mean = sum(xs) / len(xs)
    sd = math.sqrt(sum((x - mean) ** 2 for x in xs) / len(xs))
    return (mean, sd, len(xs)) if sd > 0 else None


def z_score(gih, scale):
    return None if gih is None or scale is None else (gih - scale[0]) / scale[1]


def grade_letter(z):
    """'A+' ... 'D−', 'F', or '' for a card without a rate."""
    if z is None:
        return ""
    for tier, lo in (("A", 1.5), ("B", 0.5), ("C", -0.5), ("D", -1.5)):
        if z >= lo if lo > 0 else z > lo:
            third = max(0, min(2, math.floor((z - lo) * 3 + 1e-9)))
            return tier + ("−", "", "+")[third]
    return "F"


def grade_for(gih, scale):
    """(letter, tier, z) for a win rate, or None when there is no rate. `tier` is the bare letter in
    lower case (the site's CSS class)."""
    z = z_score(gih, scale)
    if z is None:
        return None
    letter = grade_letter(z)
    return letter, letter[0].lower(), z
