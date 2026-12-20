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


class GloveGame(FakeGame):
    """Comme dans Smash : les mains sont des gants BLANCS, seul le badge change (P1 rouge, P2 bleu),
    et les noms des persos sont écrits en blanc."""

    def capture(self):
        if self.screen == "resultats":
            return super().capture()
        img = Image.new("RGB", (640, 360), (200, 120, 170))
        d = ImageDraw.Draw(img)
        for i in range(10):
            d.rectangle((i * 64 + 6, 60, i * 64 + 50, 66), fill=(255, 255, 255))      # noms en blanc
        self._glove(d, (0.2, 0.75), (220, 40, 40))                                    # main P1, immobile
        self._glove(d, tuple(self.cursor), (40, 110, 230))                            # main du bot
        return img

    @staticmethod
    def _glove(d, pos, badge):
        x, y = pos[0] * 640, pos[1] * 360
        d.rectangle((x - 3, y, x + 3, y + 10), fill=(250, 250, 250))                  # doigt
        d.ellipse((x - 14, y + 8, x + 14, y + 34), fill=(245, 248, 255))              # paume
        d.rectangle((x - 6, y + 16, x + 6, y + 26), fill=badge)                        # badge


def test_finds_its_white_glove_among_white_text_and_other_gloves():
    game = GloveGame()
    game.screen = "selection"
    img = game.capture()
    k = MenuKnowledge()
    assert k.teach_cursor(img, game.cursor[0], game.cursor[1]) and k.hand is not None
    found = k.cursor(img)
    assert abs(found[0] - game.cursor[0]) < 0.01 and abs(found[1] - game.cursor[1]) < 0.02
    k.screens["selection"] = signature(img)
    game.screen = "resultats"
    k.screens["resultats"] = signature(game.capture())
    k.tiles["aleatoire"] = list(game.tile)
    pilot = MenuPilot(game, lambda: False, lambda m: None)
    pilot._sleep = lambda s: True
    assert pilot.navigate(k, "aleatoire", lambda: game.in_match, capture=game.capture, timeout=10)
    assert abs(game.picked[0] - game.tile[0]) < 0.03 and abs(game.picked[1] - game.tile[1]) < 0.04


def test_finds_its_hand_by_motion_without_ever_being_shown_it():
    """Sa main n'a jamais été marquée : il pousse son stick, regarde ce qui bouge, et apprend son gant."""
    game = GloveGame()
    game.screen = "selection"
    k = MenuKnowledge()
    k.screens["selection"] = signature(game.capture())
    game.screen = "resultats"
    k.screens["resultats"] = signature(game.capture())
    k.tiles["aleatoire"] = list(game.tile)
    pilot = MenuPilot(game, lambda: False, lambda m: None)
    pilot._sleep = lambda s: True
    assert pilot.navigate(k, "aleatoire", lambda: game.in_match, capture=game.capture, timeout=10)
    assert abs(game.picked[0] - game.tile[0]) < 0.03 and abs(game.picked[1] - game.tile[1]) < 0.04
    assert k.hand is not None


def test_results_screen_learns_several_examples():
    """L'écran des résultats change selon le gagnant : chaque exemple montré s'ajoute aux autres."""
    k = MenuKnowledge()
    a = Image.new("RGB", (640, 360), (200, 40, 40))
    b = Image.new("RGB", (640, 360), (40, 40, 200))
    assert k.teach_screen("resultats", a) == 1
    assert k.teach_screen("resultats", b) == 2
    assert k.classify(a)[0] == "resultats" and k.classify(b)[0] == "resultats"


def test_leaves_an_unknown_results_screen_and_learns_it():
    """Résultats d'un autre gagnant (écran jamais vu) : A quand même, et il l'apprend pour la prochaine fois."""
    game = FakeGame()
    k = taught(game)
    k.screens["resultats"] = [signature(Image.new("RGB", (640, 360), (250, 250, 250)))]   # autre gagnant
    game.screen = "resultats"
    pilot = MenuPilot(game, lambda: False, lambda m: None)
    pilot._sleep = lambda s: True
    clock = [0.0]
    import bot.menus as menus
    real = menus.time.monotonic
    menus.time.monotonic = lambda: clock.__setitem__(0, clock[0] + 0.5) or clock[0]
    try:
        assert pilot.leave_results(k, lambda: False, capture=game.capture)
    finally:
        menus.time.monotonic = real
    assert game.screen == "selection" and pilot.learned
    game.screen = "resultats"
    assert k.classify(game.capture())[0] == "resultats"
