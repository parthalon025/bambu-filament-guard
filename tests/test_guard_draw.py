"""The card's pictures (guard_draw): pure arithmetic, so these run anywhere, with no screen."""
import guard_draw as draw

BG, FG, TRACK = '#1E1E22', '#00AE42', '#3A3A40'


def pixels(picture):
    """The picture as rows of '#RRGGBB', its fills and its patches laid down as Tk would."""
    w, h, fills, patches = picture
    out = [[None] * w for _ in range(h)]
    for colour, x0, y0, x1, y1 in fills:
        for y in range(y0, y1):
            for x in range(x0, x1): out[y][x] = colour
    for rows, x, y in patches:
        for dy, row in enumerate(rows):
            for dx, colour in enumerate(row): out[y + dy][x + dx] = colour
    return out

def colours(picture):
    return {c for row in pixels(picture) for c in row}


def test_contrast_is_wcags_ratio():
    assert round(draw.contrast('#FFFFFF', '#000000'), 1) == 21.0 and draw.contrast(BG, BG) == 1.0
    assert round(draw.contrast('#767676', '#FFFFFF'), 2) == 4.54                          # the grey known as the lightest to pass AA on white
    assert draw.mix('#FFFFFF', '#000000', 0.5) == '#808080'

def test_a_rounded_rectangle_is_filled_and_blends_its_corners_into_what_it_stands_on():
    picture = draw.rounded(40, 20, 6, FG, BG)
    px = pixels(picture)
    assert all(c is not None for row in px for c in row)                                # every pixel is laid down
    assert px[10][20] == FG and px[0][20] == FG and px[0][0] == BG                      # the middle and the top edge filled, the corner outside the curve
    assert any(c not in (FG, BG) for row in px[:6] for c in row[:6])                     # and the curve anti-aliased

def test_a_focus_ring_stands_apart_from_its_button_where_it_is_asked_to():
    ring = '#EFEFF0'
    px = pixels(draw.rounded(60, 34, 4, FG, BG, ring=ring, ring_w=2, inset=5, margin=2))
    middle = [px[17][x] for x in range(8)]
    assert middle == [BG, BG, ring, ring, BG, FG, FG, FG]                                # 2 outside, the ring, its gap, the button
    px = pixels(draw.rounded(60, 34, 4, FG, BG, inset=5))
    assert [px[17][x] for x in range(6)] == [BG] * 5 + [FG]                              # no ring: the button keeps its place

def test_each_mark_has_its_own_shape():
    """Status is never colour alone: the marks of the four tones, drawn in one colour, differ."""
    shapes = {kind: pixels(draw.mark(24, kind, FG, BG, BG)) for kind in draw.MARKS}
    assert len({str(v) for v in shapes.values()}) == len(draw.MARKS)

def test_a_meter_shows_the_need_the_shortfall_and_the_reserve():
    used, have, short, tick = '#00AE42', '#6E6E78', '#7C3A3E', '#EFEFF0'
    def meter(have_g, need_g, reserve):
        return colours(draw.meter(80, 16, 6, have_g, need_g, reserve, max(x for x in (have_g, need_g, 1) if x is not None), TRACK, have, used, short, tick, BG, 2))
    enough = meter(500, 100, 30)
    assert {used, have, tick} <= enough and short not in enough
    assert short in meter(20, 85, 30) and tick not in meter(20, 85, 30)                  # the need beyond the spool; a spool all reserve has no tick
    unknown = meter(None, 85, 30)
    assert not {used, have, short, tick} & unknown and TRACK in unknown                   # a spool not known: the bare track

def test_a_ring_is_as_full_as_its_spool():
    full, half, none = (pixels(draw.ring(40, share, FG, TRACK, '#FFFFFF', BG, 4, 2, '#4C4C55')) for share in (1.0, 0.5, None))
    count = lambda px: sum(row.count(FG) for row in px)
    assert count(full) > count(half) * 1.8 and count(none) == 0
    assert half[3][20] == FG and half[20][36] == FG and half[20][3] != FG                    # from the top, clockwise: the right half

def test_a_bar_fills_its_share():
    count = lambda share: sum(row.count(FG) for row in pixels(draw.bar(100, 6, share, FG, TRACK, BG)))
    assert count(0) == 0 and count(0.25) < count(0.5) < count(1.0) and count(2.0) == count(1.0)
