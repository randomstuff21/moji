"""A new page of a game: nothing of the old one stays, and the new translations come up together. And the window order that keeps
translations off other windows. Uses the pretend screen, OCR and translator of test_overlay_follows."""
import tests  # first: a temporary settings folder, and hands off the mouse

import unittest
from types import SimpleNamespace as N
from unittest import mock

import numpy as np

from PyQt6.QtWidgets import QApplication

from meikipop.config.config import config
from meikipop.gui import translate_overlay
from meikipop.gui.translate_overlay import TranslateController
from meikipop.translate import offline, watch, worker as worker_module
from meikipop.utils import window_order
from meikipop.utils.open_windows import Window
from tests.test_overlay_follows import DARK, H, SIZE, W, FollowCase, letter, noise

app = QApplication.instance() or QApplication([])

OLD = [("設定を変更する", 100, 100), ("装備を強化する", 100, 200), ("地図を広げてみ", 100, 300)]
NEW = [("冒険を続けよう", 300, 120), ("音量を調整する", 300, 220), ("言語を選択せよ", 300, 320)]


class TestTurning(FollowCase):
    def setUp(self):
        super().setUp()
        self.screen.texts = list(OLD)
        self.start()

    def test_nothing_of_the_old_page_stays_for_even_one_look(self):
        self.screen.texts = list(NEW)
        self.look()
        self.assertFalse(self.texts() & {t for t, _, _ in OLD})

    def test_also_when_the_new_page_has_text_in_the_same_places(self):
        self.screen.texts = [(new, x, y) for (new, _, _), (_, x, y) in zip(NEW, OLD)]
        self.look()
        self.assertFalse(self.texts() & {t for t, _, _ in OLD})
        self.look(6)
        self.assertEqual(self.texts(), {t for t, _, _ in NEW})

    def test_a_page_that_comes_back_is_not_translated_again(self):
        self.screen.texts = list(NEW)
        self.look(8)
        self.asked.clear()
        self.screen.texts = list(OLD)
        self.look(6)
        self.assertEqual(self.texts(), {t for t, _, _ in OLD})
        self.assertEqual(self.asked, [])

    def test_one_label_that_changes_is_no_new_page(self):
        self.screen.texts = [NEW[0][:1] + OLD[0][1:]] + OLD[1:]
        self.look()
        self.assertEqual(self.texts(), {t for t, _, _ in OLD})  # the old translation waits for the new one
        self.look(6)
        self.assertEqual(self.texts(), {NEW[0][0], OLD[1][0], OLD[2][0]})


class TestNoNewPage(FollowCase):
    """What looks a little like another page, but isn't one."""

    def test_the_next_line_of_a_dialogue_in_front_of_a_moving_scene(self):
        noise = np.random.default_rng(4).integers(0, 255, (H // 40 + 1, W // 40 + 40, 3), np.uint8)
        noise = noise.repeat(40, 0).repeat(40, 1)

        def look(times=1):
            for _ in range(times):
                self.step = getattr(self, "step", 0) + 9
                self.screen.behind = noise[:H, self.step:self.step + W].copy()
                self.screen.behind[380:480, 60:W - 60] = DARK  # the box is opaque
                self.look()
        self.screen.texts = [("村の井戸は枯れた", 100, 420)]
        look(40)
        self.assertEqual(self.texts(), {"村の井戸は枯れた"})
        self.screen.texts = [("山の竜を倒してくれ", 100, 420)]
        for _ in range(8):
            look()
            self.assertTrue(self.texts(), "nothing between the two lines")
        self.assertEqual(self.texts(), {"山の竜を倒してくれ"})

    def test_a_few_lost_labels_of_a_menu_that_sways_are_no_new_page(self):
        def block(uid):
            return N(uid=uid, outgoing=0.0, doubt_since=0.0, floats=False, swayed_at=0.0, busy_since=[])
        blocks = self.worker.blocks = [block(i) for i in range(36)]
        lost = blocks[:3]

        def turned(others):
            states = {b.uid: watch.GONE if b in lost else others for b in blocks}
            return self.worker._has_turned(lost, None, None, self.now, states)
        self.assertFalse(turned(watch.KEPT))  # all of them move, as the labels of some games do
        self.assertTrue(turned(watch.SAME))   # the others stand still, so a part of the page was replaced
        lost = blocks[:12]
        self.assertTrue(turned(watch.KEPT))

    def test_the_helpers_step_aside_while_moji_looks(self):
        import threading, time
        worker = self.worker
        worker.watching, worker.on_screen = threading.get_ident(), [1]
        worker.began_at = time.perf_counter()
        began = time.perf_counter()
        worker._step_aside()  # the thread that looks never waits for itself
        self.assertLess(time.perf_counter() - began, 0.02)
        other = threading.Thread(target=worker._step_aside)
        other.start()
        time.sleep(0.02)
        self.assertTrue(other.is_alive())
        worker.began_at = 0.0
        other.join(1)
        self.assertFalse(other.is_alive())

    def test_a_label_that_sways_is_still_there(self):
        self.screen.texts = list(OLD)
        self.look()
        self.worker.pools = ()
        before, read = worker_module.Frame(self.screen.shot(), self.now, (), self.worker.area), self.screen.scan(None)
        self.screen.texts = [(t, x + 3, y + 2) for t, x, y in OLD]
        self.worker.frame = worker_module.Frame(self.screen.shot(), self.now, (), self.worker.area)
        self.assertFalse(self.worker._has_left(read, before))


class TestClosedWindow(FollowCase):
    def test_its_texts_go_with_it(self):
        """They never move over to the window that was behind it, not even for one picture."""
        page, window = self.windows[0], Window(2, (80, 80, 500, 160), "Another program")
        self.windows = [window, page]
        self.start()
        hosts = {b.original: b.host for b in self.shown}
        self.assertEqual(sorted(hosts.values()), [1, 2])
        inside = next(t for t, host in hosts.items() if host == 2)
        self.windows = [page]
        self.look()  # its last picture is still on the screen while it fades out
        self.assertEqual(self.texts(), set(hosts) - {inside})
        self.look(4)  # and it is read once more while it fades
        self.assertEqual(self.texts(), set(hosts) - {inside})
        self.screen.texts = [t for t in self.screen.texts if t[0] != inside]
        self.look(12)
        self.assertEqual(self.texts(), set(hosts) - {inside})


class TestPlaces(FollowCase):
    def test_the_same_label_a_little_further_on_the_next_page_gets_its_own_place(self):
        label = "設定を変更する"
        self.screen.texts = [(label, 100, 100), *OLD[1:], ("進捗を保存する", 100, 400), ("遊戯を終了する", 100, 500)]
        self.start()
        before = next(b for b in self.shown if b.original == label)
        self.screen.texts = [(t, x + 200, y) for t, x, y in NEW]
        self.look(4)
        self.screen.texts = [(label, 106, 104), *NEW[1:]]
        places = set()
        for _ in range(8):
            self.look()
            places |= {tuple(a - b for a, b in zip(b.lines[0], before.lines[0])) for b in self.shown if b.original == label}
        self.assertTrue(places)
        for place in places:  # never in the old place, not even at first. The box is measured anew, so it may be a pixel off
            self.assertLessEqual(max(abs(a - b) for a, b in zip(place, (6, 4, 6, 4))), 1, places)


class TestLookout(FollowCase):
    """The page changes while the watching thread is busy with something that takes long."""

    def setUp(self):
        super().setUp()
        self.screen.texts = list(OLD)
        self.start()
        self.worker._capture = object()

    def look_out(self):
        frame = worker_module.Frame(self.screen.shot(), self.now, (), self.worker.area)
        with mock.patch.object(self.worker, "_capture_window", lambda area: frame):
            self.worker._take_off(self.worker.on_screen)

    def finish(self):
        self.worker._capture = None

    def test_an_old_page_does_not_wait_until_it_is_done(self):
        self.screen.texts = [NEW[0], NEW[1]]
        self.look_out()
        self.assertEqual(self.texts(), set())
        self.worker.dirty = True
        self.worker._show()  # what it was busy with is of the old page
        self.assertEqual(self.texts(), set())
        self.finish()
        self.look(6)
        self.assertEqual(self.texts(), {t for t, _, _ in NEW[:2]})

    def test_what_is_still_there_stays(self):
        self.look_out()
        self.screen.texts = [OLD[0], OLD[1], NEW[2]]
        self.look_out()  # one label that changed
        self.assertEqual((self.texts(), self.updates), ({t for t, _, _ in OLD}, 0))
        self.finish()

    def test_a_false_alarm_is_put_right_at_the_next_look(self):
        self.screen.texts = list(NEW)
        self.look_out()
        self.screen.texts = list(OLD)
        self.finish()
        self.look()
        self.assertEqual(self.texts(), {t for t, _, _ in OLD})


class TestLeft(FollowCase):
    """Another page comes up while the OCR still reads this one."""

    def setUp(self):
        super().setUp()
        self.screen.texts = list(OLD)
        self.look()
        self.worker.pools = ()
        self.before = self.frame()
        self.read = self.screen.scan(None)

    def frame(self):
        return worker_module.Frame(self.screen.shot(), self.now, (), self.worker.area)

    def left(self, texts):
        self.screen.texts = texts
        self.worker.frame = self.frame()
        return self.worker._has_left(self.read, self.before)

    def test_a_page_that_is_gone_is_not_translated(self):
        self.assertTrue(self.left(list(NEW)))
        self.assertTrue(self.left([]))

    def test_the_same_page_or_one_new_label_is_fine(self):
        self.assertFalse(self.left(list(OLD)))
        self.assertFalse(self.left([*OLD[:2], NEW[2]]))

    def test_it_never_waits_forever_for_a_page_that_stays(self):
        self.worker.left_in_a_row = 2
        self.assertFalse(self.left(list(NEW)))


class TestReadsTheNewPage(FollowCase):
    """The page turns while the one before is still being read. The new one must not have to wait for its turn after that."""

    def test_at_once_after_an_old_reading(self):
        self.screen.texts = list(OLD)
        self.start()
        self.look(12)  # everything is known, so it only reads now and then
        worker = self.worker
        worker.pools, worker.ocr_processor.ocr_backend.runs_locally = (None, None), True
        for last in (worker.read_frame, None):  # the old reading didn't count, because everything has moved
            started = []
            now = worker.frame.taken_at + 0.1
            worker.read_of, worker.turned_at, worker.last_read_end, worker.read_frame = now - 0.3, now - 0.2, now - 0.01, last
            frame = N(taken_at=now, changes=lambda other: np.ones((9, 9), bool))
            with mock.patch.object(worker, "_start_reading", started.append):
                worker._read_if_needed(frame, True)
            self.assertEqual(started, [frame])
        worker.read_of = worker.turned_at + 0.1  # and when it was the new page, it waits as always
        started = []
        with mock.patch.object(worker, "_start_reading", started.append):
            worker._read_if_needed(frame, True)
        self.assertEqual(started, [])


class TestSizes(FollowCase):
    def test_a_title_does_not_get_the_size_of_the_button_that_says_the_same(self):
        worker = self.worker
        button = worker_module.TranslatedBlock("設定", "Settings", 0, 0, .1, .02)
        button.size, button.font_px, button.hidden_since = 28.0, 17, 1.0
        worker.hidden = [button]
        for size, px in ((44.0, 0), (29.0, 17)):
            title = worker_module.TranslatedBlock("設定", "", 0, 0, .1, .02)
            title.size = size
            self.assertIs(worker._reuse(title, []), button)
            self.assertEqual((title.translated, title.font_px), ("Settings", px))


class TestErrors(FollowCase):
    """Something goes wrong in the watching thread. It must not come again at every look, with the old translations still there."""

    def test_a_known_text_that_reaches_out_of_the_picture(self):
        self.screen.texts = list(OLD)
        self.start()
        self.screen.texts = list(NEW)
        self.look(8)
        for b in self.worker.remembered.values():  # as after a window came back in another size
            b.watched.rect = watch.shifted(b.watched.rect, 0, -2000)
        self.screen.texts = [("終了する前に確認", 200, 420), *NEW[1:]]
        self.look(6)
        self.assertEqual(self.texts(), {t for t, _, _ in self.screen.texts})

    def test_a_text_that_is_cut_off_is_not_remembered_like_that(self):
        self.screen.texts = list(OLD)
        self.start()
        worker = self.worker
        good = {k: b.watched.rect for k, b in worker.remembered.items()}
        b = worker.blocks[0]
        b.watched.rect = watch.shifted(b.watched.rect, 0, -110)  # out at the top, as while its window comes back
        worker._remember(worker.blocks)
        self.assertEqual({k: b.watched.rect for k, b in worker.remembered.items()}, good)
        rect, before = b.nearby
        self.assertFalse(b.watched.is_complete(before, before, rect))

    def test_after_an_error_it_starts_over(self):
        self.screen.texts = list(OLD)
        self.start()
        worker = self.worker
        self.assertTrue(worker.remembered)
        with mock.patch.object(self.overlay, "show_blocks"):  # the controller hides it then
            worker._start_over()
        self.assertEqual((self.texts(), len(worker.remembered), worker.blocks), (set(), 0, []))
        self.look(6)
        self.assertEqual(self.texts(), {t for t, _, _ in OLD})


class TestNextPage(FollowCase):
    """The translator is only asked for what is on the screen now, and for all of it at once."""

    def setUp(self):
        super().setUp()
        self.screen.texts = list(OLD)
        self.start()
        self.sent = []
        for thing, name, value in ((self.worker, "_start", lambda pool, work, texts, generation: self.sent.append(list(texts))),
                                   (self.worker, "effective_engine", lambda: worker_module.Offline.NAME)):
            patch = mock.patch.object(thing, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def read(self, texts, turned_at):
        self.worker.pools = None, None
        self.worker.frame.taken_at = self.worker.merged_at + 1
        self.worker.turned_at = self.worker.merged_at + turned_at
        paragraphs = [N(full_text=t, box=N(center_x=0.5, center_y=0.1 * i, width=0.2, height=0.05)) for i, t in enumerate(texts)]
        self.worker._ask_ahead(paragraphs, self.worker.frame)
        return self.sent[-1] if self.sent else []

    def test_a_text_that_goes_on_like_an_old_one_waits_only_while_it_may_be_typed(self):
        longer = OLD[0][0] + "には"
        self.assertEqual(self.read([longer], -1), [])
        self.assertEqual(self.read([longer], 0.5), [longer])

    def test_requests_of_the_old_page_end_when_it_turns(self):
        self.worker.ahead = [t for t, _, _ in OLD]
        with mock.patch.object(worker_module.offline_translator, "drop") as drop:
            self.screen.texts = [(t, x + 200, y) for t, x, y in NEW]
            self.look()
        self.assertEqual(drop.call_args_list[0].args[0], set())
        self.assertNotIn(OLD[0][0], self.worker.ahead)


class TestTogether(unittest.TestCase):
    """The page's translations are ready one after the other."""

    def setUp(self):
        self.now = 100.0
        self.worker = worker_module.TranslateWorker(N(running=False), N(ocr_lock=None, ocr_backend=None))
        self.worker.pools = ()
        self.worker.turned_at, self.worker.merged_at = 100.0, 100.1
        patch = mock.patch.object(worker_module.time, "perf_counter", lambda: self.now)
        patch.start()
        self.addCleanup(patch.stop)

    def block(self, translated=""):
        return N(translated=translated, waits=False, released=False, failed=False, outgoing=0.0, first_seen=100.1, watched=None,
                 original="x", uid=0)

    def test_they_come_up_in_one_step(self):
        page = self.worker.blocks = [self.block("a"), self.block("b"), self.block(), self.block()]
        self.now = 100.4
        self.assertFalse(self.worker._release())
        for b in page:
            b.translated = "c"
        self.assertTrue(self.worker._release())
        self.assertTrue(all(b.released for b in page))

    def test_one_slow_text_does_not_hold_up_the_others_for_long(self):
        page = self.worker.blocks = [self.block("a"), self.block("b"), self.block("c"), self.block()]
        self.now = 100.1 + worker_module.TOGETHER_FOR + 0.01
        self.assertTrue(self.worker._release())
        self.assertEqual([b.released for b in page], [True, True, True, False])

    def test_a_single_line_never_waits(self):
        self.worker.blocks = [self.block("a"), self.block()]
        self.now = 100.2
        self.assertTrue(self.worker._release())


class TestScenery(unittest.TestCase):
    """What is left when a text in front of a game's picture goes away."""

    def picture(self, behind, *chars, color=(250, 250, 250)):
        image = behind.copy()
        for i, c in enumerate(chars):
            area = image[100:100 + SIZE, 100 + i * SIZE:100 + (i + 1) * SIZE]
            area[letter(c)] = color
        return image

    def test_the_scenery_is_not_taken_for_the_next_line(self):
        rng = np.random.default_rng(5)
        behind = rng.integers(20, 200, (600, 800, 1), np.uint8).repeat(3, axis=2)
        behind = behind // 2 + noise(3) // 2
        text = watch.Watched(self.picture(behind, *"始まるよ"), [(100, 100, 100 + 4 * SIZE, 100 + SIZE)], SIZE, color=(250, 250, 250))
        self.assertEqual(text.compare(behind), watch.GONE)
        self.assertFalse(text.text_here(behind))

    def test_the_first_letter_of_the_next_line_in_a_box_is_noticed(self):
        for color in ((250, 250, 250), (250, 210, 90)):  # also if somebody else speaks, in another color
            behind = np.full((600, 800, 3), 40, np.uint8)
            text = watch.Watched(self.picture(behind, *"始まるよ"), [(100, 100, 100 + 4 * SIZE, 100 + SIZE)], SIZE, color=(250, 250, 250))
            self.assertTrue(text.text_here(self.picture(behind, "次", color=color)))
            self.assertFalse(text.text_here(behind))


class TestSentences(unittest.TestCase):
    def test_a_long_text_is_cut_and_nothing_is_lost(self):
        text = "青いプレゼントを集めよう。中には武器や色んなパワーアップが入ってるよ。バナナには気をつけてね！"
        parts = offline.sentences(text)
        self.assertEqual(len(parts), 3)
        self.assertEqual("".join(parts), text)

    def test_what_belongs_together_stays_together(self):
        for text in ("短い文。もう一つ。", "彼は「行こう。早く行こう。もう時間がない。みんなが待っている」と大きな声で何度も言った"):
            self.assertEqual(offline.sentences(text), [text])

    def test_numbers_are_not_cut(self):
        text = "이 게임의 새로운 버전은 1.5.2 이며 이전 버전보다 훨씬 더 빠르고 안정적으로 실행됩니다"
        self.assertEqual(offline.sentences(text), [text])

    def test_less_context_for_a_page(self):
        context = "\n".join(["Other text on the screen:"] + ["とても長い説明の文がここにあります"] * 20)
        self.assertEqual(offline.brief("青いプレゼントを集めよう、中には武器", context), "")
        short = offline.brief("設定", context)
        self.assertTrue(short.startswith("Other text on the screen:"))
        self.assertLess(len(short), 120)

    def test_only_old_requests_that_nobody_needs_are_dropped(self):
        translator = offline.OfflineTranslator()
        jobs = translator._jobs = [offline._Job("古い", 1.0), offline._Job("まだある", 1.0), offline._Job("新しい", 3.0)]
        translator.drop({"まだある"}, 2.0)
        self.assertEqual([j.dropped for j in jobs], [True, False, False])


class PretendWindows:
    """Windows' order of windows, the front one first. Only the numbers in `above_all` are always on top."""

    def __init__(self, *order, above_all=(), hidden=()):
        self.order, self.above_all, self.hidden = list(order), set(above_all), set(hidden)

    def GetWindow(self, window, which):
        at = self.order.index(window) + (1 if which == 2 else -1)
        return self.order[at] if 0 <= at < len(self.order) else None

    def IsWindow(self, window):
        return window in self.order

    def IsWindowVisible(self, window):
        return window not in self.hidden

    def GetWindowLongW(self, window, _):
        return window_order.ABOVE_ALL if window in self.above_all else 0

    def SetWindowPos(self, window, after, *_):
        self.order.remove(window)
        if after == window_order.NOT_TOPMOST:
            self.above_all.discard(window)
        if after == window_order.TOPMOST:
            self.above_all.add(window)
        at = 0 if after == window_order.TOPMOST else \
            sum(w in self.above_all for w in self.order) if after in (window_order.TOP, window_order.NOT_TOPMOST) else self.order.index(after) + 1
        if after and after > 0 and after in self.above_all:
            self.above_all.add(window)
        self.order.insert(at, window)
        return 1


class TestOrder(unittest.TestCase):
    OWN, GAME, CHAT, BAR = 1, 2, 3, 4

    def put(self, *order, **more):
        windows = PretendWindows(*order, **more)
        with mock.patch.object(window_order, "_load", lambda: windows):
            self.assertTrue(window_order.put_directly_above(self.OWN, self.GAME, (self.BAR,)))
        return windows

    def test_right_above_the_game_and_behind_every_other_window(self):
        for order in ((1, 3, 2), (3, 2, 1), (2, 3, 1), (3, 1, 2)):
            windows = self.put(*order)
            self.assertEqual(windows.order.index(self.OWN) + 1, windows.order.index(self.GAME), order)
            self.assertEqual(windows.order.index(self.CHAT) < windows.order.index(self.OWN), order.index(3) < order.index(2), order)

    def test_not_above_all_windows_unless_the_game_is(self):
        self.assertNotIn(self.OWN, self.put(1, 3, 2, above_all=(1,)).above_all)
        self.assertIn(self.OWN, self.put(2, 3, 1, above_all=(2,)).above_all)

    def test_whether_the_game_covers_them(self):
        for order, behind in (((2, 1, 3), True), ((3, 2, 4, 1), True), ((1, 2, 3), False), ((2, 3), False)):
            windows = PretendWindows(*order)
            with mock.patch.object(window_order, "_load", lambda: windows):
                self.assertEqual(window_order.is_behind(self.OWN, self.GAME), behind, order)

    def test_a_game_that_was_closed(self):
        windows = PretendWindows(1, 3)
        with mock.patch.object(window_order, "_load", lambda: windows):
            self.assertFalse(window_order.put_directly_above(self.OWN, self.GAME))


class TestBackInPlace(unittest.TestCase):
    """Windows was busy, so the translations could not be put right above the game. They hide, but only until it works."""

    def setUp(self):
        self.controller = TranslateController(mock.Mock())
        self.addCleanup(self.controller.inplace.deleteLater)
        for timer in (self.controller._order_timer, self.controller._put_down):  # or they go on after the overlay is gone
            self.addCleanup(timer.stop)
        self.overlay = self.controller.inplace
        self.overlay.host, self.overlay.host_frame, self.overlay.parked = 2, (0, 0, 800, 600), False
        self.works = True
        for thing, name, value in ((self.overlay, "_is_real", lambda: True), (self.overlay, "isVisible", lambda: True),
                                   (window_order, "cloak", lambda *_: None), (window_order, "frame_of", lambda window: self.overlay.host_frame),
                                   (window_order, "put_directly_above", lambda *_: self.works), (config, "translate_area", "0")):
            patch = mock.patch.object(thing, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def test_they_come_back_at_the_next_check(self):
        self.works = False
        self.controller._check_order()
        self.assertTrue(self.overlay.parked)
        self.controller._check_order()
        self.assertTrue(self.overlay.parked)
        self.works = True
        self.controller._check_order()
        self.assertFalse(self.overlay.parked)

    def test_it_tries_again_much_sooner_but_not_forever(self):
        self.controller._order_timer.start(translate_overlay.ORDER_EVERY)
        self.works = False
        self.controller._check_order()
        self.assertEqual(self.controller._order_timer.interval(), translate_overlay.SOON_EVERY)
        for _ in range(translate_overlay.SOON_TRIES):
            self.controller._check_order()
        self.assertEqual(self.controller._order_timer.interval(), translate_overlay.ORDER_EVERY)
        self.works = True
        self.controller._check_order()
        self.assertFalse(self.overlay.parked)
        self.assertEqual(self.controller._order_timer.interval(), translate_overlay.ORDER_EVERY)

    def test_behind_the_game_they_need_not_hide(self):
        self.works = False
        with mock.patch.object(window_order, "is_behind", lambda *_: True):
            self.controller._check_order()
            self.assertFalse(self.overlay.parked)
            self.assertEqual(self.controller._order_timer.interval(), translate_overlay.SOON_EVERY)
            self.overlay.behind_since -= translate_overlay.BEHIND_FOR  # it does not work at all
            self.controller._check_order()
            self.assertTrue(self.overlay.parked)
        self.works = True
        self.controller._check_order()
        self.assertEqual((self.overlay.parked, self.overlay.behind_since), (False, 0.0))

    def test_not_while_the_window_is_still_moved(self):
        self.overlay.parked = True
        self.controller._put_down.start()
        self.controller._check_order()
        self.assertTrue(self.overlay.parked)


if __name__ == "__main__":
    unittest.main()
