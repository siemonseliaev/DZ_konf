"""Модульные тесты транслятора учебного конфигурационного языка в TOML."""

import os
import subprocess
import sys
import unittest

from src.DZ import ConfigSyntaxError, translate


class TestConfigTranslator(unittest.TestCase):
    """Набор тестов для проверки синтаксиса, вычислений и CLI."""

    def test_comments_single_and_multiline(self) -> None:
        """Проверяет однострочные и многострочные комментарии."""
        src = """
        ; Однострочный комментарий
        #[
          Это многострочный
          комментарий
        ]#
        PORT = 8080
        """
        toml_out = translate(src)
        self.assertIn("PORT = 8080", toml_out)

    def test_numbers_and_strings(self) -> None:
        """Проверяет числа в научной нотации и строки q(...)."""
        src = """
        SCI = 1.5e2
        NEG_SCI = -2.0E-1
        GREETING = q(Привет, мир!)
        """
        toml_out = translate(src)
        self.assertIn("SCI = 150.0", toml_out)
        self.assertIn("NEG_SCI = -0.2", toml_out)
        self.assertIn('GREETING = "Привет, мир!"', toml_out)

    def test_nested_structs_and_constants(self) -> None:
        """Проверяет вложенные словари struct, var и вычисления в $...$."""
        src = """
        var BASE_PORT = 8000
        var OFFSET = 80
        var CHAR_A = q(A)

        APP = struct {
            NAME = q(ServiceA),
            PORT = $BASE_PORT OFFSET +$,
            CODE_A = $CHAR_A ord$,
            DB = struct {
                HOST = q(localhost),
                POOL = struct {
                    MAX_CONN = $BASE_PORT 200 +$,
                    TAG = q(primary),
                },
            },
        }
        """
        toml_out = translate(src)
        self.assertIn("[APP]", toml_out)
        self.assertIn('NAME = "ServiceA"', toml_out)
        self.assertIn("PORT = 8080", toml_out)
        self.assertIn("CODE_A = 65", toml_out)
        self.assertIn("[APP.DB]", toml_out)
        self.assertIn('HOST = "localhost"', toml_out)
        self.assertIn("[APP.DB.POOL]", toml_out)
        self.assertIn("MAX_CONN = 8200", toml_out)
        self.assertIn('TAG = "primary"', toml_out)

    def test_ord_function_variants(self) -> None:
        """Проверяет работу функции ord() в постфиксных выражениях."""
        src = """
        var LETTER = q(Z)
        POSTFIX_ORD = $LETTER ord$
        CALL_ORD = $ord(q(a))$
        SUM_ORD = $ord(q(A)) 10 +$
        """
        toml_out = translate(src)
        self.assertIn("POSTFIX_ORD = 90", toml_out)
        self.assertIn("CALL_ORD = 97", toml_out)
        self.assertIn("SUM_ORD = 75", toml_out)

    def test_syntax_errors(self) -> None:
        """Проверяет выброс ConfigSyntaxError при некорректном вводе."""
        invalid_inputs = [
            "bad_name = 1",
            "#[ незакрытый комментарий",
            "S = q(незакрытая строка",
            "X = $UNKNOWN_VAR 1 +$",
            "STRUCT_BAD = struct { A = 1",
        ]
        for bad in invalid_inputs:
            with self.subTest(bad=bad):
                with self.assertRaises(ConfigSyntaxError):
                    translate(bad)

    def test_cli_stdin_stdout(self) -> None:
        """Проверяет работу CLI через stdin и stdout на src/DZ.py."""
        repo_root = os.path.abspath(
            os.path.join(os.path.dirname(__file__), "..")
        )
        script_path = os.path.join(repo_root, "src", "DZ.py")
        proc = subprocess.run(
            [sys.executable, script_path],
            input="var X = 10\nRES = $X 5 +$\n",
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stdout.strip(), "RES = 15")


if __name__ == "__main__":
    unittest.main()