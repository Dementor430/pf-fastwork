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

    def test_without_a_flags_line_nothing_is_claimed(self):
        for text in ("", "model name\t: X\nprocessor\t: 0\n"):
            with self.subTest(text):
                cpu = machine.parse_cpuinfo(text)
                self.assertEqual((cpu.sha_ni, cpu.avx2, cpu.avx512, cpu.hypervisor), (None, None, None, None))
                self.assertEqual(cpu.sha_ni_label, "unknown")

    def test_arm_without_sha2_is_a_known_no(self):
        self.assertIs(machine.parse_cpuinfo("Features\t: fp asimd\n").sha_ni, False)

    def test_hypervisor_flag_is_detected(self):
        self.assertIs(machine.parse_cpuinfo("flags\t: fpu hypervisor avx2\n").hypervisor, True)
        self.assertIs(machine.parse_cpuinfo(COFFEE_LAKE).hypervisor, False)


class VirtualizationTest(unittest.TestCase):
    def test_wsl2_kernel_is_named(self):
        cpu = machine.parse_cpuinfo("flags\t: fpu hypervisor\n")
        self.assertEqual(machine.virtualization(cpu, "6.6.87.2-microsoft-standard-WSL2"), "WSL2")

    def test_other_hypervisor_is_reported(self):
        cpu = machine.parse_cpuinfo("flags\t: fpu hypervisor\n")
        self.assertEqual(machine.virtualization(cpu, "6.12.1-generic"), "hypervisor")

    def test_bare_metal(self):
        self.assertEqual(machine.virtualization(machine.parse_cpuinfo(COFFEE_LAKE), "6.12.1-generic"), "none detected")

    def test_unknown_without_flags(self):
        self.assertEqual(machine.virtualization(machine.parse_cpuinfo(""), "6.12.1-generic"), "unknown")


class MemoryTest(unittest.TestCase):
    def test_available_memory_in_bytes(self):
        text = "MemTotal:       16326840 kB\nMemFree:  100 kB\nMemAvailable:   12691920 kB\n"
        self.assertEqual(machine.parse_meminfo(text), 12691920 * 1024)

    def test_unknown_without_the_line(self):
        self.assertIsNone(machine.parse_meminfo(""))

    def test_job_larger_than_memory_gets_a_warning(self):
        warnings = machine.page_cache_warnings({"huge": 20 << 30, "model": 4 << 30}, available=12 << 30)
        self.assertEqual(len(warnings), 1)
        self.assertRegex(warnings[0], "huge.*20.0 GiB.*12.0 GiB")

    def test_no_warning_when_memory_is_unknown_or_sufficient(self):
        self.assertEqual(machine.page_cache_warnings({"model": 4 << 30}, available=12 << 30), [])
        self.assertEqual(machine.page_cache_warnings({"model": 4 << 30}, available=None), [])


class LabelTest(unittest.TestCase):
    def test_sha_ni_label(self):
        self.assertEqual(machine.parse_cpuinfo(ZEN).sha_ni_label, "yes")
        self.assertEqual(machine.parse_cpuinfo(COFFEE_LAKE).sha_ni_label, "no")


if __name__ == "__main__":
    unittest.main()
