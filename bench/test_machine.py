import unittest

import machine

COFFEE_LAKE = """processor\t: 0
vendor_id\t: GenuineIntel
model name\t: Intel(R) Core(TM) i9-9900K CPU @ 3.60GHz
flags\t\t: fpu vme sse2 ssse3 avx avx2 bmi2 rdseed adx
processor\t: 1
model name\t: Intel(R) Core(TM) i9-9900K CPU @ 3.60GHz
flags\t\t: fpu vme sse2 ssse3 avx avx2 bmi2 rdseed adx
"""

ZEN = """processor\t: 0
model name\t: AMD Ryzen 9 7950X 16-Core Processor
flags\t\t: fpu sse2 avx avx2 avx512f sha_ni vaes
"""

ARM = """processor\t: 0
BogoMIPS\t: 50.00
Features\t: fp asimd aes sha1 sha2 crc32
"""


class ParseCpuinfoTest(unittest.TestCase):
    def test_reference_cpu_has_avx2_but_no_sha_ni(self):
        cpu = machine.parse_cpuinfo(COFFEE_LAKE)
        self.assertEqual(cpu.model, "Intel(R) Core(TM) i9-9900K CPU @ 3.60GHz")
        self.assertEqual(cpu.logical_cpus, 2)
        self.assertFalse(cpu.sha_ni)
        self.assertTrue(cpu.avx2)
        self.assertFalse(cpu.avx512)

    def test_sha_ni_and_avx512_are_detected(self):
        cpu = machine.parse_cpuinfo(ZEN)
        self.assertTrue(cpu.sha_ni)
        self.assertTrue(cpu.avx512)

    def test_flag_names_match_whole_words_only(self):
        cpu = machine.parse_cpuinfo("model name\t: X\nflags\t\t: not_sha_ni sha_ni_like avx2x\n")
        self.assertFalse(cpu.sha_ni)
        self.assertFalse(cpu.avx2)

    def test_arm_sha2_counts_as_sha_extension(self):
        cpu = machine.parse_cpuinfo(ARM)
        self.assertEqual(cpu.model, "unknown")
        self.assertTrue(cpu.sha_ni)
        self.assertEqual(cpu.logical_cpus, 1)

    def test_empty_text_is_unknown(self):
        cpu = machine.parse_cpuinfo("")
        self.assertEqual((cpu.model, cpu.logical_cpus, cpu.sha_ni), ("unknown", 0, False))


class LabelTest(unittest.TestCase):
    def test_sha_ni_label(self):
        self.assertEqual(machine.parse_cpuinfo(ZEN).sha_ni_label, "yes")
        self.assertEqual(machine.parse_cpuinfo(COFFEE_LAKE).sha_ni_label, "no")


if __name__ == "__main__":
    unittest.main()
