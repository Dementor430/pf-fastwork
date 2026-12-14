import unittest

import table


class RenderTest(unittest.TestCase):
    def test_columns_are_padded_and_numbers_right_aligned(self):
        text = table.render(["Variant", "MB/s"], [["stock", "90"], ["prototype hashlib", "401"]], right=[1])
        self.assertEqual(
            text,
            "| Variant           | MB/s |\n"
            "|-------------------|-----:|\n"
            "| stock             |   90 |\n"
            "| prototype hashlib |  401 |",
        )

    def test_pipe_in_cell_is_escaped(self):
        self.assertIn("a\\|b", table.render(["x"], [["a|b"]]))

    def test_row_with_wrong_cell_count_is_an_error(self):
        with self.assertRaises(ValueError):
            table.render(["a", "b"], [["only one"]])

    def test_no_rows_renders_header_only(self):
        self.assertEqual(table.render(["a"], []), "| a |\n|---|")


if __name__ == "__main__":
    unittest.main()
