"""pipe.py 管道外部命令纯逻辑单测（1.18.44）。"""

import unittest

from scratchpad import pipe


class TestNormalizeTrailingNewline(unittest.TestCase):
    def test_输入无尾换行去掉输出一个换行(self):
        self.assertEqual(pipe.normalize_trailing_newline("b\na", "a\nb\n"), "a\nb")

    def test_输入有尾换行保留输出尾换行(self):
        self.assertEqual(pipe.normalize_trailing_newline("b\na\n", "a\nb\n"), "a\nb\n")

    def test_输出无尾换行不变(self):
        self.assertEqual(pipe.normalize_trailing_newline("b\na", "a\nb"), "a\nb")

    def test_多个尾换行只去一个(self):
        self.assertEqual(pipe.normalize_trailing_newline("x", "y\n\n"), "y\n")


class TestRunPipe(unittest.TestCase):
    def test_sort(self):
        self.assertEqual(pipe.run_pipe("sort", "b\na\n").text, "a\nb\n")

    def test_sort_unique(self):
        self.assertEqual(pipe.run_pipe("sort -u", "b\na\nb\n").text, "a\nb\n")

    def test_管道链(self):
        self.assertEqual(pipe.run_pipe("tr 'a-z' 'A-Z' | sort", "b\na").text, "A\nB")

    def test_awk带引号参数(self):
        self.assertEqual(pipe.run_pipe("awk '{print $2}'", "a 1\nb 2").text, "1\n2")

    def test_空文本输入(self):
        self.assertEqual(pipe.run_pipe("cat", "").text, "")

    def test_空命令报错(self):
        with self.assertRaises(pipe.PipeError):
            pipe.run_pipe("   ", "x")

    def test_非零退出码报错(self):
        with self.assertRaises(pipe.PipeError):
            pipe.run_pipe("exit 7", "x")

    def test_命令不存在报错(self):
        with self.assertRaises(pipe.PipeError):
            pipe.run_pipe("nonexistent_cmd_xyz_98765", "x")

    def test_输出超上限报错(self):
        with self.assertRaises(pipe.PipeError):
            pipe.run_pipe("head -c 2048 /dev/zero | tr '\\0' 'x'", "x",
                          max_output_bytes=100)

    def test_超时报错(self):
        with self.assertRaises(pipe.PipeError):
            pipe.run_pipe("sleep 5", "x", timeout=1)

    def test_返回命令与预设表(self):
        out = pipe.run_pipe("  sort  ", "b\na")
        self.assertEqual(out.command, "sort")
        self.assertIn("sort -u", pipe.PRESET_COMMANDS)
        self.assertIn("awk '{print $1}'", pipe.PRESET_COMMANDS)


if __name__ == "__main__":
    unittest.main()
