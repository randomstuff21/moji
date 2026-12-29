"""The graphics driver can start again while a game runs. Then Moji must connect to the window again. It once cut the window
out of the screen from then on, with everything that lay over it, and its translations blinked."""
import tests  # first: a temporary settings folder, and hands off the mouse

import unittest
from unittest import mock

from meikipop.screenshot import window_capture
from meikipop.translate import worker as worker_module
from tests.test_overlay_follows import FollowCase


class FakeCapture:
    made, broken = 0, False

    def __init__(self, window=None):
        FakeCapture.made += 1
        if FakeCapture.broken:
            raise window_capture.Failed("Windows error 0x887a0005")
        self.screen = FakeCapture.screen

    def latest(self, rect):
        if FakeCapture.broken:
            raise window_capture.Failed("Windows error 0x887a0005")
        return self.screen.shot()

    def close(self):
        pass


class TestTheDriverStartsAgain(FollowCase):
    def setUp(self):
        super().setUp()
        FakeCapture.made, FakeCapture.broken, FakeCapture.screen = 0, False, self.screen
        shot = self.screen.shot()
        self.area = {"left": 0, "top": 0, "width": shot.width, "height": shot.height}
        for patch in (mock.patch.object(window_capture, "Capture", FakeCapture),
                      mock.patch.object(worker_module.window_order, "frame_of", lambda window: (0, 0, shot.width, shot.height)),
                      mock.patch.object(self.worker, "_has_dialog", lambda area: False)):
            patch.start()
            self.addCleanup(patch.stop)
        self.worker.window, self.worker.pools = 77, self.worker.pools or object()

    def picture(self):
        return self.worker._capture_window(self.area)

    def test_it_connects_again(self):
        self.assertIsNotNone(self.picture())
        FakeCapture.broken = True
        for _ in range(3):  # the screen isn't used instead: that would need None
            self.assertIsNotNone(self.picture())
        FakeCapture.broken = False
        self.assertIsNotNone(self.picture())
        self.assertNotIn(77, self.worker._no_capture)
        self.assertIsNotNone(self.worker._capture)

    def test_it_does_not_try_forever(self):
        self.assertIsNotNone(self.picture())
        FakeCapture.broken = True
        for _ in range(worker_module.CAPTURES_LOST + 2):
            last = self.picture()
        self.assertIsNone(last)
        self.assertIn(77, self.worker._no_capture)

    def test_a_window_that_never_worked_is_left_alone(self):
        FakeCapture.broken = True
        self.assertIsNone(self.picture())
        self.assertIn(77, self.worker._no_capture)


if __name__ == "__main__":
    unittest.main()
