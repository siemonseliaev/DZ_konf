
"""CLI-транслятор учебного конфигурационного языка в формат TOML (Вариант №19)."""

from __future__ import annotations

import os
import re
import sys
from dataclasses import dataclass
from typing import Any

MAX_LINE_LENGTH = 80
BINARY_OPERAND_COUNT = 2
SINGLE_STACK_SIZE = 1
SINGLE_CHAR_LEN = 1
EMPTY_DEPTH = 0
ESCAPE_STEP = 2

NAME_RE = re.compile(r"[_A-Z][_a-zA-Z0-9]*")
NUMBER_RE = re.compile(r"[+-]?(?:\d+\.\d*|\.\d+|\d+)(?:[eE][+-]?\d+)?")
WORD_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
TOML_BARE_KEY_RE = re.compile(r"[A-Za-z0-9_-]+")

SINGLE_CHAR_TOKENS = {
    "{": "LBRACE",
    "}": "RBRACE",
    "=": "EQ",
    ",": "COMMA",
    "(": "LPAREN",
    ")": "RPAREN",
}

ESCAPE_MAP = {
    "n": "\n",
    "t": "\t",
    "r": "\r",
    "\\": "\\",
    ")": ")",
}


class ConfigSyntaxError(Exception):
    """Ошибка лексического или синтаксического анализа."""


@dataclass(frozen=True)
class Token:
    """Лексема входного конфигурационного языка."""

    kind: str
    value: Any
    pos: int


def _parse_number_value(raw: str) -> int | float:
    """Преобразует числовую строку в int или float."""
    is_float = "." in raw or "e" in raw or "E" in raw
    if is_float:
        return float(raw)
    return int(raw)


class Lexer:
    """Лексический анализатор учебного конфигурационного языка."""

    def __init__(self, text: str) -> None:
        """Инициализирует лексер исходным текстом."""
        self.text = text
        self.n = len(text)
        self.i = 0

    def _skip_line_comment(self) -> None:
        """Пропускает однострочный комментарий до конца строки."""
        while self.i < self.n and self.text[self.i] != "\n":
            self.i += 1

    def _skip_block_comment(self) -> None:
        """Пропускает многострочный комментарий вида #[ ... ]#."""
        start = self.i
        end = self.text.find("]#", self.i + ESCAPE_STEP)
        if end == -1:
            raise ConfigSyntaxError(
                f"Незакрытый многострочный комментарий на позиции {start}"
            )
        self.i = end + ESCAPE_STEP

    def _skip_ws_and_comments(self) -> None:
        """Пропускает пробельные символы и комментарии."""
        while self.i < self.n:
            ch = self.text[self.i]
            if ch.isspace():
                self.i += 1
            elif ch == ";":
                self._skip_line_comment()
            elif self.text.startswith("#[", self.i):
                self._skip_block_comment()
            else:
                break

    def _read_escape(self) -> str:
        """Считывает escape-последовательность внутри строки q(...)."""
        if self.i + SINGLE_CHAR_LEN >= self.n:
            raise ConfigSyntaxError(
                f"Незавершённая escape-последовательность на позиции {self.i}"
            )
        nxt = self.text[self.i + SINGLE_CHAR_LEN]
        self.i += ESCAPE_STEP
        return ESCAPE_MAP.get(nxt, nxt)

    def _read_quoted_string(self, start: int) -> Token:
        """Считывает строковый литерал вида q(...)."""
        self.i += ESCAPE_STEP
        buf: list[str] = []
        closed = False
        while self.i < self.n:
            ch = self.text[self.i]
            if ch == "\\":
                buf.append(self._read_escape())
            elif ch == ")":
                self.i += SINGLE_CHAR_LEN
                closed = True
                break
            else:
                buf.append(ch)
                self.i += SINGLE_CHAR_LEN
        if not closed:
            raise ConfigSyntaxError(
                f"Незакрытая строка q(...) начиная с позиции {start}"
            )
        return Token("STRING", "".join(buf), start)

    def _read_const_expr(self, start: int) -> Token:
        """Считывает постфиксное константное выражение $...$."""
        end = self.text.find("$", self.i + SINGLE_CHAR_LEN)
        if end == -1:
            raise ConfigSyntaxError(
                f"Незакрытое константное выражение '$' на позиции {start}"
            )
        expr_body = self.text[self.i + SINGLE_CHAR_LEN : end]
        self.i = end + SINGLE_CHAR_LEN
        return Token("CONST_EXPR", expr_body, start)

    def _is_number_start(self, ch: str) -> bool:
        """Проверяет, начинается ли текущая позиция с числа."""
        if ch.isdigit():
            return True
        if ch in "+-" and self.i + SINGLE_CHAR_LEN < self.n:
            nxt = self.text[self.i + SINGLE_CHAR_LEN]
            return nxt.isdigit() or nxt == "."
        return False

    def _read_number(self, start: int) -> Token:
        """Считывает целое, вещественное или экспоненциальное число."""
        match = NUMBER_RE.match(self.text, self.i)
        if not match:
            raise ConfigSyntaxError(f"Некорректное число на позиции {start}")
        raw = match.group(0)
        self.i = match.end()
        return Token("NUMBER", _parse_number_value(raw), start)

    def _read_word_token(self, start: int) -> Token:
        """Считывает идентификатор или ключевое слово (struct, var)."""
        name_match = NAME_RE.match(self.text, self.i)
        if name_match:
            ident = name_match.group(0)
            self.i = name_match.end()
            return Token("NAME", ident, start)

        kw_match = WORD_RE.match(self.text[self.i :])
        if kw_match:
            word = kw_match.group(0)
            self.i += len(word)
            if word == "struct":
                return Token("STRUCT", word, start)
            if word == "var":
                return Token("VAR", word, start)
            raise ConfigSyntaxError(
                f"Некорректное имя '{word}' на позиции {start} "
                "(ожидается шаблон [_A-Z][_a-zA-Z0-9]*)"
            )

        raise ConfigSyntaxError(
            f"Неожиданный символ '{self.text[self.i]}' на позиции {self.i}"
        )

    def _next_token(self) -> Token:
        """Считывает следующую лексему из потока."""
        self._skip_ws_and_comments()
        if self.i >= self.n:
            return Token("EOF", None, self.i)

        start = self.i
        ch = self.text[self.i]
        has_q_prefix = (
            ch == "q"
            and self.i + SINGLE_CHAR_LEN < self.n
            and self.text[self.i + SINGLE_CHAR_LEN] == "("
        )
        if has_q_prefix:
            return self._read_quoted_string(start)
        if ch == "$":
            return self._read_const_expr(start)
        if ch in SINGLE_CHAR_TOKENS:
            self.i += SINGLE_CHAR_LEN
            return Token(SINGLE_CHAR_TOKENS[ch], ch, start)
        if self._is_number_start(ch):
            return self._read_number(start)
        if ch.isalpha() or ch == "_":
            return self._read_word_token(start)

        raise ConfigSyntaxError(f"Неожиданный символ '{ch}' на позиции {self.i}")

    def tokenize(self) -> list[Token]:
        """Разбивает весь входной текст на список токенов."""
        tokens: list[Token] = []
        while True:
            tok = self._next_token()
            tokens.append(tok)
            if tok.kind == "EOF":
                return tokens


class Parser:
    """Синтаксический анализатор и вычислитель константных выражений."""

    def __init__(self, tokens: list[Token]) -> None:
        """Инициализирует парсер списком токенов."""
        self.tokens = tokens
        self.pos = 0
        self.constants: dict[str, Any] = {}

    def _peek(self, offset: int = 0) -> Token:
        """Возвращает токен со смещением offset без продвижения курсора."""
        idx = self.pos + offset
        if idx >= len(self.tokens):
            return self.tokens[-1]
        return self.tokens[idx]

    def _consume(self, expected_kind: str | None = None) -> Token:
        """Считывает и возвращает текущий токен, проверяя тип при необходимости."""
        tok = self._peek()
        if expected_kind is not None and tok.kind != expected_kind:
            raise ConfigSyntaxError(
                f"Ожидался токен {expected_kind}, получен {tok.kind} "
                f"({tok.value!r}) на позиции {tok.pos}"
            )
        self.pos += SINGLE_CHAR_LEN
        return tok

    def parse_program(self) -> dict[str, Any]:
        """Разбирает корневые объявления констант и структур."""
        result: dict[str, Any] = {}
        while self._peek().kind != "EOF":
            tok = self._peek()
            if tok.kind == "VAR":
                self._parse_var_decl()
            elif tok.kind == "NAME":
                key = self._consume("NAME").value
                self._consume("EQ")
                val = self._parse_value()
                if self._peek().kind == "COMMA":
                    self._consume("COMMA")
                result[key] = val
            else:
                raise ConfigSyntaxError(
                    f"Неожиданная конструкция '{tok.value}' ({tok.kind}) "
                    f"на позиции {tok.pos}"
                )
        return result

    def _parse_var_decl(self) -> None:
        """Разбирает объявление константы вида var ИМЯ = значение."""
        self._consume("VAR")
        name = self._consume("NAME").value
        self._consume("EQ")
        val = self._parse_value()
        if self._peek().kind == "COMMA":
            self._consume("COMMA")
        self.constants[name] = val

    def _parse_value(self) -> Any:
        """Разбирает значение: число, строку q(...), struct или $выражение$."""
        tok = self._peek()
        if tok.kind == "NUMBER":
            return self._consume("NUMBER").value
        if tok.kind == "STRING":
            return self._consume("STRING").value
        if tok.kind == "STRUCT":
            return self._parse_struct()
        if tok.kind == "CONST_EXPR":
            expr_tok = self._consume("CONST_EXPR")
            return self._eval_postfix_expr(expr_tok.value, expr_tok.pos)
        raise ConfigSyntaxError(
            "Ожидалось значение (число, строка, struct или $выражение$), "
            f"получено {tok.kind} ({tok.value!r}) на позиции {tok.pos}"
        )

    def _parse_struct(self) -> dict[str, Any]:
        """Разбирает словарь struct { ИМЯ = значение, ... }."""
        self._consume("STRUCT")
        self._consume("LBRACE")
        obj: dict[str, Any] = {}
        while self._peek().kind != "RBRACE":
            if self._peek().kind == "EOF":
                raise ConfigSyntaxError("Незакрытый словарь struct { ... }")
            key = self._consume("NAME").value
            self._consume("EQ")
            obj[key] = self._parse_value()
            if self._peek().kind == "COMMA":
                self._consume("COMMA")
            elif self._peek().kind != "RBRACE":
                raise ConfigSyntaxError(
                    "Ожидалась ',' или '}' после элемента словаря "
                    f"на позиции {self._peek().pos}"
                )
        self._consume("RBRACE")
        return obj

    def _apply_plus(self, stack: list[Any], expr: str) -> None:
        """Применяет оператор сложения '+' к двум верхним элементам стека."""
        if len(stack) < BINARY_OPERAND_COUNT:
            raise ConfigSyntaxError(
                f"Недостаточно операндов для '+' в выражении ${expr}$"
            )
        right = stack.pop()
        left = stack.pop()
        both_str = isinstance(left, str) and isinstance(right, str)
        both_num = isinstance(left, (int, float)) and isinstance(right, (int, float))
        if both_str or both_num:
            stack.append(left + right)
            return
        raise ConfigSyntaxError(
            f"Несовместимые типы для сложения в выражении ${expr}$: "
            f"{type(left).__name__} и {type(right).__name__}"
        )

    def _extract_parens(self, expr: str, idx: int) -> tuple[bool, str, int]:
        """Считывает необязательные круглые скобки после идентификатора."""
        if idx >= len(expr) or expr[idx] != "(":
            return False, "", idx
        depth = SINGLE_CHAR_LEN
        cursor = idx + SINGLE_CHAR_LEN
        while cursor < len(expr) and depth > EMPTY_DEPTH:
            if expr[cursor] == "(":
                depth += SINGLE_CHAR_LEN
            elif expr[cursor] == ")":
                depth -= SINGLE_CHAR_LEN
            cursor += SINGLE_CHAR_LEN
        if depth != EMPTY_DEPTH:
            raise ConfigSyntaxError(f"Незакрытая скобка в выражении ${expr}$")
        inner = expr[idx + SINGLE_CHAR_LEN : cursor - SINGLE_CHAR_LEN].strip()
        return True, inner, cursor

    def _resolve_ord_arg(
        self, has_parens: bool, inner: str, stack: list[Any], expr: str
    ) -> Any:
        """Определяет аргумент функции ord() из скобок или стека."""
        if has_parens and inner:
            if inner in self.constants:
                return self.constants[inner]
            if inner.startswith("q(") and inner.endswith(")"):
                return inner[ESCAPE_STEP:-SINGLE_CHAR_LEN]
            raise ConfigSyntaxError(
                f"Неподдерживаемый аргумент ord({inner}) в выражении ${expr}$"
            )
        if not stack:
            raise ConfigSyntaxError(
                f"Недостаточно аргументов для ord в выражении ${expr}$"
            )
        return stack.pop()

    def _apply_word(
        self, word: str, has_parens: bool, inner: str, stack: list[Any], expr: str
    ) -> None:
        """Обрабатывает имя константы или вызов функции ord."""
        if word == "ord":
            arg = self._resolve_ord_arg(has_parens, inner, stack, expr)
            if not isinstance(arg, str) or len(arg) != SINGLE_CHAR_LEN:
                raise ConfigSyntaxError(
                    "Функция ord() ожидает строку из одного символа, "
                    f"получено: {arg!r}"
                )
            stack.append(ord(arg))
            return
        if word in self.constants:
            stack.append(self.constants[word])
            return
        raise ConfigSyntaxError(
            f"Неизвестный идентификатор '{word}' в константном выражении ${expr}$"
        )

    def _eval_postfix_expr(self, expr: str, base_pos: int) -> Any:
        """Вычисляет постфиксное выражение внутри $...$."""
        stack: list[Any] = []
        idx = 0
        length = len(expr)
        while idx < length:
            if expr[idx].isspace():
                idx += SINGLE_CHAR_LEN
            elif expr[idx] == "+" and (
                idx + SINGLE_CHAR_LEN >= length
                or not expr[idx + SINGLE_CHAR_LEN].isdigit()
            ):
                idx += SINGLE_CHAR_LEN
                self._apply_plus(stack, expr)
            elif NUMBER_RE.match(expr, idx):
                match = NUMBER_RE.match(expr, idx)
                assert match is not None
                stack.append(_parse_number_value(match.group(0)))
                idx = match.end()
            elif WORD_RE.match(expr[idx:]):
                w_match = WORD_RE.match(expr[idx:])
                assert w_match is not None
                word = w_match.group(0)
                has_parens, inner, idx = self._extract_parens(
                    expr, idx + len(word)
                )
                self._apply_word(word, has_parens, inner, stack, expr)
            else:
                raise ConfigSyntaxError(
                    f"Неожиданный символ '{expr[idx]}' "
                    f"на позиции {base_pos + idx} в выражении ${expr}$"
                )
        if len(stack) != SINGLE_STACK_SIZE:
            raise ConfigSyntaxError(
                f"Некорректный стек после выражения ${expr}$: {stack}"
            )
        return stack[0]


def _format_toml_key(key: str) -> str:
    """Форматирует ключ TOML (без кавычек для простых ключей)."""
    if TOML_BARE_KEY_RE.fullmatch(key):
        return key
    return f'"{key}"'


def _escape_toml_string(val: str) -> str:
    """Экранирует спецсимволы в строковом значении TOML."""
    return (
        val.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\n", "\\n")
        .replace("\t", "\\t")
        .replace("\r", "\\r")
    )


def _format_toml_value(val: Any) -> str:
    """Форматирует скалярное значение в синтаксис TOML."""
    if isinstance(val, bool):
        return "true" if val else "false"
    if isinstance(val, int):
        return str(val)
    if isinstance(val, float):
        if val.is_integer() and "e" not in str(val).lower():
            return f"{val:.1f}"
        return repr(val)
    if isinstance(val, str):
        return f'"{_escape_toml_string(val)}"'
    raise ConfigSyntaxError(
        f"Неподдерживаемый тип значения для TOML: {type(val).__name__}"
    )


def _emit_table(
    lines: list[str], table: dict[str, Any], prefix: list[str]
) -> None:
    """Добавляет строки секции TOML и её вложенных таблиц."""
    scalars = [(k, v) for k, v in table.items() if not isinstance(v, dict)]
    tables = [(k, v) for k, v in table.items() if isinstance(v, dict)]

    if prefix:
        header = ".".join(_format_toml_key(part) for part in prefix)
        lines.append(f"[{header}]")

    for key, val in scalars:
        lines.append(f"{_format_toml_key(key)} = {_format_toml_value(val)}")

    for key, subtable in tables:
        if lines and lines[-1] != "":
            lines.append("")
        _emit_table(lines, subtable, prefix + [key])


def to_toml(data: dict[str, Any]) -> str:
    """Преобразует распарсенное дерево конфигураций в строку формата TOML."""
    lines: list[str] = []
    _emit_table(lines, data, [])
    return "\n".join(lines) + ("\n" if lines else "")


def translate(source: str) -> str:
    """Транслирует текст учебного конфигурационного языка в TOML."""
    tokens = Lexer(source).tokenize()
    ast = Parser(tokens).parse_program()
    return to_toml(ast)


def main() -> int:
    """Точка входа CLI: читает stdin и выводит TOML в stdout."""
    source = sys.stdin.read()
    try:
        output = translate(source)
    except ConfigSyntaxError as exc:
        print(f"Синтаксическая ошибка: {exc}", file=sys.stderr)
        return 1
    sys.stdout.write(output)
    return 0


def get_script_path() -> str:
    """Возвращает путь к текущему файлу скрипта."""
    return os.path.abspath(__file__)


if __name__ == "__main__":
    raise SystemExit(main())