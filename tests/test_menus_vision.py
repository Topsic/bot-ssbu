"""Navigation dans les menus avec les yeux : faux Ryujinx dessiné avec Pillow."""

from PIL import Image, ImageDraw

from bot.menus import MenuPilot
from bot.screen import MenuKnowledge, signature

BLUE = (40, 90, 230)


class FakeGame:
    """Écran des résultats -> A -> sélection des persos (curseur bleu qui suit le stick) -> + -> combat."""

    def __init__(self):
        self.screen = "resultats"
        self.cursor = [0.8, 0.6]
        self.stick = (0.0, 0.0)
        self.picked = None
        self.in_match = False
        self.tile = (0.35, 0.22)
        self.token = None

    # ---- manette virtuelle
    def send(self, pad):
        self.stick = (pad.lx, pad.ly)
        if self.screen == "selection" and (pad.lx or pad.ly):
            self.cursor[0] = min(1.0, max(0.0, self.cursor[0] + pad.lx * 0.03))
            self.cursor[1] = min(1.0, max(0.0, self.cursor[1] - pad.ly * 0.03))

    def press_raw(self, *buttons):
        if "A" in buttons:
            if self.screen == "resultats":
                self.screen = "selection"
            elif self.screen == "selection":
                self.picked = tuple(self.cursor)
        if "START" in buttons and self.screen == "selection" and self.picked:
            self.in_match = True

    def release(self):
        pass

    # ---- image
    def capture(self):
        img = Image.new("RGB", (640, 360), (20, 20, 20) if self.screen == "resultats" else (200, 190, 170))
        d = ImageDraw.Draw(img)
        if self.screen == "resultats":
            d.rectangle((100, 100, 540, 260), fill=(250, 220, 40))
        else:
            for i in range(10):
                d.rectangle((i * 64, 20, i * 64 + 56, 70), fill=(90, 90, 90))
            if self.token:      # jeton « P2 » posé sur le perso du match d'avant : même bleu, plus gros
                tx, ty = self.token[0] * 640, self.token[1] * 360
                d.ellipse((tx - 16, ty - 16, tx + 16, ty + 16), fill=BLUE)
            x, y = self.cursor[0] * 640, self.cursor[1] * 360
            d.ellipse((x - 10, y - 6, x + 10, y + 14), fill=BLUE)     # main bleue, doigt en haut
        return img


def taught(game):
    k = MenuKnowledge()
    game.screen = "resultats"
    k.screens["resultats"] = signature(game.capture())
    game.screen = "selection"
    img = game.capture()
    k.screens["selection"] = signature(img)
    k.teach_cursor(img, 0.8, 0.6 + 4 / 360)
    k.tiles["aleatoire"] = list(game.tile)
    game.screen = "resultats"
    return k


def test_navigates_from_results_to_a_new_match_on_the_random_tile():
    game = FakeGame()
    k = taught(game)
    pilot = MenuPilot(game, lambda: False, lambda m: None)
    pilot._sleep = lambda s: True          # pas d'attente réelle
    assert pilot.navigate(k, "aleatoire", lambda: game.in_match, capture=game.capture, timeout=5)
    assert game.picked is not None
    assert abs(game.picked[0] - game.tile[0]) < 0.03 and abs(game.picked[1] - game.tile[1]) < 0.04


def test_keeps_same_character_when_asked():
    game = FakeGame()
    game.picked = (0.5, 0.5)
    k = taught(game)
    pilot = MenuPilot(game, lambda: False, lambda m: None)
    pilot._sleep = lambda s: True
    assert pilot.navigate(k, "", lambda: game.in_match, capture=game.capture, timeout=5)
    assert game.picked == (0.5, 0.5)


def test_knowledge_roundtrip(tmp_path):
    game = FakeGame()
    k = taught(game)
    k.save(tmp_path / "menus.json")
    k2 = MenuKnowledge.load(tmp_path / "menus.json")
    assert k2.ready() and k2.tiles["aleatoire"] == list(game.tile)
    assert k2.classify(game.capture())[0] == "resultats"


def test_follows_the_hand_not_the_p2_token():
    """Après un match, le jeton bleu du bot reste sur son ancien perso : il ne faut pas le prendre
    pour le curseur (sinon le bot pousse le stick sans jamais voir « son curseur » bouger)."""
    game = FakeGame()
    k = taught(game)
    game.token = (0.6, 0.45)
    pilot = MenuPilot(game, lambda: False, lambda m: None)
    pilot._sleep = lambda s: True
    assert pilot.navigate(k, "aleatoire", lambda: game.in_match, capture=game.capture, timeout=5)
    assert abs(game.picked[0] - game.tile[0]) < 0.03 and abs(game.picked[1] - game.tile[1]) < 0.04


def test_never_looks_at_the_ryujinx_console():
    from bot.screen import is_game_window, pick_game_window
    assert not is_game_window("Ryujinx Console 1.4.0", "CASCADIA_HOSTING_WINDOW_CLASS")
    assert not is_game_window("Ryujinx Console 1.4.0", "ConsoleWindowClass")
    assert is_game_window("Ryujinx 1.4.0 - Super Smash Bros. Ultimate v13.0.3", "Avalonia-1234")
    found = [(1, "Ryujinx 1.4.0"), (2, "Ryujinx 1.4.0 - Super Smash Bros. Ultimate v13.0.3")]
    assert pick_game_window(found) == 2
