"""Tests with the firmware in firmware/; skipped for a version that is not complete. Empty CMOS, no machine data."""
import unittest

from d11 import firmware as F
from d11 import lab, mod_check
from d11.machine import build


class Version:
    version = None

    @classmethod
    def setUpClass(cls):
        if F.missing(F.scan()[0], cls.version):
            raise unittest.SkipTest(f'firmware V{cls.version} not complete')
        cls.s, cls.r = lab.boot(cls.version, cmos=None)

    @classmethod
    def tearDownClass(cls):
        cls.s.close()

    def test_boots_without_unknown_accesses(self):
        for b in self.s.boards:
            self.assertEqual(b.beyond_ram(), [], b.name)
        self.assertEqual([c for _, c in self.r.errors], [])

    def test_keys_change_the_screen_and_power_off_seals_the_cmos(self):
        from d11 import screen
        before = bytes(screen.compose(self.s))
        self.r.key('Programmieren', gap=9000)
        self.assertTrue(mod_check.differences(before, bytes(screen.compose(self.s))))
        self.assertTrue(self.s.power_down())
        self.assertTrue(any(self.s.cmos))

    def test_same_start_gives_the_same_result(self):
        results = []
        for _ in range(2):
            s = build(F.load(self.version))
            s.run(4000)
            results.append((s.global_ram[:], [b.pc for b in s.boards]))
            s.close()
        self.assertEqual(*results)


class V707(Version, unittest.TestCase):
    version = '7.07'


class V4274B(Version, unittest.TestCase):
    version = '4.274B'


if __name__ == '__main__':
    unittest.main()
