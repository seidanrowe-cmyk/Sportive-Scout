"""Finding where the camera looks: make up a camera, draw the pitch through it, and check
that the fit finds the same spots on the pitch again. Plus the small-ball finder."""
import numpy as np

from src import ball, camera, pitch, tracking

PLACE = np.array([2.0, 12.0, 8.0, 105.0, 64.0])
SIZE = (1920, 1080)


def _picture(pan, tilt, zoom, seed=0):
    """What `tracking.observe` would save for this made-up camera."""
    rng = np.random.default_rng(seed)
    view = np.array([np.radians(pan), np.radians(tilt), np.log(zoom), 0.0])
    to_pic = camera.homographies(view, PLACE, SIZE)

    def seen(points):
        px, front = camera._apply(to_pic, np.asarray(points, float))
        px = px[0][front[0]]
        return px[(px[:, 0] > 0) & (px[:, 0] < SIZE[0]) & (px[:, 1] > 0) & (px[:, 1] < SIZE[1])]
    lines = seen(camera.pitch_lines(*PLACE[3:]))
    lines = lines[rng.choice(len(lines), min(400, len(lines)), replace=False)]
    feet = seen(rng.uniform([5, 5], [100, 59], (22, 2)))
    spots = camera.to_meters(feet, view, PLACE, SIZE)
    away = np.hypot(np.hypot(spots[:, 0] - 54.5, spots[:, 1] - 76), 8)
    tall = zoom * SIZE[0] * camera.PLAYER_HEIGHT / away
    far = seen([[30 + d, 0] for d in range(0, 50, 5)])
    top = np.polyfit(far[:, 0], far[:, 1], 1).tolist()
    persons = [[x - t / 6, y - t, t / 3, t, 0.9, None] for (x, y), t in zip(feet.tolist(), tall)]
    return {"w": SIZE[0], "h": SIZE[1], "lines": (lines + rng.normal(0, 1, lines.shape)).tolist(),
            "touchline": top, "persons": persons, "balls": []}, view


def test_find_view_recovers_where_players_stand():
    for pan, tilt, zoom in ((-25, 12, 0.7), (4, 15, 0.6), (30, 12, 0.8)):
        obs, true = _picture(pan, tilt, zoom)
        view = camera.find_view(obs, PLACE.tolist(), 0.0)
        assert view is not None
        feet = camera.Picture.of(obs).feet
        gap = camera.to_meters(feet, view, PLACE, SIZE) - camera.to_meters(feet, true, PLACE, SIZE)
        assert np.hypot(*gap.T).max() < 1.0


def test_find_view_says_nothing_when_there_are_no_lines():
    obs, _ = _picture(0, 15, 0.6)
    assert camera.find_view(dict(obs, lines=[]), PLACE.tolist(), 0.0) is None


def test_learn_needs_enough_pictures():
    obs, _ = _picture(0, 15, 0.6)
    assert camera.learn([obs] * 3) is None


def test_people_and_balls_beside_the_pitch_are_dropped_when_the_view_is_known():
    obs, view = _picture(4, 15, 0.6)
    bench, _ = camera._apply(camera.homographies(view, PLACE, SIZE), np.array([[52.0, 67.0]]))
    x, y = bench[0][0]
    coach = [x - 10, y - 60, 20, 60, 0.9, None]
    obs = dict(obs, seconds=0.0, place=PLACE.tolist(), view=view.tolist(),
               persons=obs["persons"] + [coach], balls=[[x, y - 8, 8, 8, 0.9]])
    out = tracking.clean_observations([obs])[0]
    assert coach not in out["persons"] and out["balls"] == []
    assert len(out["persons"]) == len(obs["persons"]) - 1


def test_unsure_picture_is_skipped_not_guessed():
    assert tracking.find_spotter({"place": PLACE.tolist(), "view": None}, None, None) == (None, None)


def _grass(people=()):
    frame = np.full((540, 960, 3), (70, 120, 50), np.uint8)
    for x, y, w, h in people:
        frame[y:y + h, x:x + w] = 235
    return frame


def test_small_ball_found_on_open_grass_but_not_at_feet():
    people = [(100, 200, 20, 60), (400, 260, 20, 60), (700, 180, 20, 60), (820, 300, 20, 60)]
    frame = _grass(people)
    frame[400:408, 500:508] = 240                       # the ball: 8 px, players 60 px tall
    frame[255:262, 122:129] = 240                       # something white at a player's feet
    mask, _ = pitch.grass_mask(frame)
    found = ball.find(frame, mask, [(*p, 0.9) for p in people])
    assert [(round(b[0]), round(b[1])) for b in found] == [(500, 400)]
