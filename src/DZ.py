#!/usr/bin/env python3
"""CLI-транслятор учебного конфигурационного языка в формат TOML (Вариант №19)."""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass
from typing import Any


class ConfigSyntaxError(Exception):
    """Ошибка лексического или синтаксического анализа."""


@dataclass(frozen=True)
class Token:
    kind: str
    value: Any
    pos: int


NAME_RE = re.compile(r"[_A-Z][_a-zA-Z0-9]*")
# Поддерживает как научную нотацию ([+-]?\d+\.?\d*[eE][+-]?\d+),
# так и обычные целые и вещественные числа.
NUMBER_RE = re.compile(r"[+-]?(?:\d+\.\d*|\.\d+|\d+)(?:[eE][+-]?\d+)?")


class Lexer:
    def __init__(self, text: str) -> None:
        self.text = text
        self.n = len(text)
        self.i = 0

    def _skip_ws_and_comments(self) -> None:
        while self.i < self.n:
            ch = self.text[self.i]
            if ch.isspace():
                self.i += 1
            elif ch == ";":
                while self.i < self.n and self.text[self.i] != "\n":
                    self.i += 1
            elif self.text.startswith("#[", self.i):
                end = self.text.find("]#", self.i + 2)
                if end == -1:
                    raise ConfigSyntaxError(
                        f"Незакрытый многострочный комментарий на позиции {self.i}"
                    )
                self.i = end + 2
            else:
                break

    def tokenize(self) -> list[Token]:
        tokens: list[Token] = []
        while True:
            self._skip_ws_and_comments()
            if self.i >= self.n:
                tokens.append(Token("EOF", None, self.i))
                return tokens

            start = self.i
            ch = self.text[self.i]

            # Строка вида q(...)
            if ch == "q" and self.i + 1 < self.n and self.text[self.i + 1] == "(":
                self.i += 2
                buf: list[str] = []
                closed = False
                while self.i < self.n:
                    c = self.text[self.i]
                    if c == "\\":
                        if self.i + 1 >= self.n:
                            raise ConfigSyntaxError(
                                "Незавершённая escape-последовательность "
                                f"на позиции {self.i}"
                            )
                        nxt = self.text[self.i + 1]
                        escape_map = {
                            "n": "\n",
                            "t": "\t",
                            "r": "\r",
                            "\\": "\\",
                            ")": ")",
                        }
                        buf.append(escape_map.get(nxt, nxt))
                        self.i += 2
                    elif c == ")":
                        self.i += 1
                        closed = True
                        break
                    else:
                        buf.append(c)
                        self.i += 1
                if not closed:
                    raise ConfigSyntaxError(
                        f"Незакрытая строка q(...) начиная с позиции {start}"
                    )
                tokens.append(Token("STRING", "".join(buf), start))
                continue

            # Константное выражение $...$
            if ch == "$":
                end = self.text.find("$", self.i + 1)
                if end == -1:
                    raise ConfigSyntaxError(
                        f"Незакрытое константное выражение '$' на позиции {start}"
                    )
                expr_body = self.text[self.i + 1 : end]
                self.i = end + 1
                tokens.append(Token("CONST_EXPR", expr_body, start))
                continue

            # Одиночные символы-разделители
            single_map = {
                "{": "LBRACE",
                "}": "RBRACE",
                "=": "EQ",
                ",": "COMMA",
                "(": "LPAREN",
                ")": "RPAREN",
            }
            if ch in single_map:
                self.i += 1
                tokens.append(Token(single_map[ch], ch, start))
                continue

            # Числа (включая знак + / - перед числом)
            if ch.isdigit() or (
                ch in "+-"
                and self.i + 1 < self.n
                and (self.text[self.i + 1].isdigit() or self.text[self.i + 1] == ".")
            ):
                m = NUMBER_RE.match(self.text, self.i)
                if m:
                    raw = m.group(0)
                    self.i = m.end()
                    val: int | float = (
                        float(raw)
                        if ("." in raw or "e" in raw or "E" in raw)
                        else int(raw)
                    )
                    tokens.append(Token("NUMBER", val, start))
                    continue

            # Ключевые слова и имена
            if ch.isalpha() or ch == "_":
                m_name = NAME_RE.match(self.text, self.i)
                if m_name:
                    ident = m_name.group(0)
                    self.i = m_name.end()
                    tokens.append(Token("NAME", ident, start))
                    continue

                m_kw = re.match(r"[a-zA-Z_][a-zA-Z0-9_]*", self.text[self.i :])
                if m_kw:
                    word = m_kw.group(0)
                    self.i += len(word)
                    if word == "struct":
                        tokens.append(Token("STRUCT", word, start))
                    elif word == "var":
                        tokens.append(Token("VAR", word, start))
                    else:
                        raise ConfigSyntaxError(
                            f"Некорректное имя '{word}' на позиции {start} "
                            "(ожидается шаблон [_A-Z][_a-zA-Z0-9]*)"
                        )
                    continue

            raise ConfigSyntaxError(
                f"Неожиданный символ '{ch}' на позиции {self.i}"
            )


class Parser:
    def __init__(self, tokens: list[Token]) -> None:
        self.tokens = tokens
        self.pos = 0
        self.constants: dict[str, Any] = {}

    def _peek(self, offset: int = 0) -> Token:
        idx = self.pos + offset
        if idx >= len(self.tokens):
            return self.tokens[-1]
        return self.tokens[idx]

    def _consume(self, expected_kind: str | None = None) -> Token:
        tok = self._peek()
        if expected_kind is not None and tok.kind != expected_kind:
            raise ConfigSyntaxError(
                f"Ожидался токен {expected_kind}, получен {tok.kind} "
                f"({tok.value!r}) на позиции {tok.pos}"
            )
        self.pos += 1
        return tok

    def parse_program(self) -> dict[str, Any]:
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
        self._consume("VAR")
        name = self._consume("NAME").value
        self._consume("EQ")
        val = self._parse_value()
        if self._peek().kind == "COMMA":
            self._consume("COMMA")
        self.constants[name] = val

    def _parse_value(self) -> Any:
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
        self._consume("STRUCT")
        self._consume("LBRACE")
        obj: dict[str, Any] = {}
        while self._peek().kind != "RBRACE":
            if self._peek().kind == "EOF":
                raise ConfigSyntaxError("Незакрытый словарь struct { ... }")
            key = self._consume("NAME").value
            self._consume("EQ")
            val = self._parse_value()
            obj[key] = val
            if self._peek().kind == "COMMA":
                self._consume("COMMA")
            elif self._peek().kind != "RBRACE":
                raise ConfigSyntaxError(
                    "Ожидалась ',' или '}' после элемента словаря "
                    f"на позиции {self._peek().pos}"
                )
        self._consume("RBRACE")
        return obj

    def _eval_postfix_expr(self, expr: str, base_pos: int) -> Any:
        """Вычисляет постфиксное выражение внутри $...$."""
        stack: list[Any] = []
        i = 0
        n = len(expr)

        while i < n:
            if expr[i].isspace():
                i += 1
                continue

            # Строка q(...) внутри выражения
            if expr[i] == "q" and i + 1 < n and expr[i + 1] == "(":
                i += 2
                buf: list[str] = []
                closed = False
                while i < n:
                    if expr[i] == ")":
                        i += 1
                        closed = True
                        break
                    buf.append(expr[i])
                    i += 1
                if not closed:
                    raise ConfigSyntaxError(
                        "Незакрытая строка q(...) в константном выражении "
                        f"на позиции {base_pos + i}"
                    )
                stack.append("".join(buf))
                continue

            # Оператор сложения '+'
            if expr[i] == "+" and (i + 1 >= n or not expr[i + 1].isdigit()):
                i += 1
                if len(stack) < 2:
                    raise ConfigSyntaxError(
                        f"Недостаточно операндов для '+' в выражении ${expr}$"
                    )
                b = stack.pop()
                a = stack.pop()
                if isinstance(a, str) and isinstance(b, str):
                    stack.append(a + b)
                elif isinstance(a, (int, float)) and isinstance(b, (int, float)):
                    stack.append(a + b)
                else:
                    raise ConfigSyntaxError(
                        f"Несовместимые типы для сложения в выражении ${expr}$: "
                        f"{type(a).__name__} и {type(b).__name__}"
                    )
                continue

            # Число
            m_num = NUMBER_RE.match(expr, i)
            if m_num:
                raw = m_num.group(0)
                i = m_num.end()
                val: int | float = (
                    float(raw)
                    if ("." in raw or "e" in raw or "E" in raw)
                    else int(raw)
                )
                stack.append(val)
                continue

            # Функция ord / ord() / ord(arg) или имя константы
            m_word = re.match(r"[A-Za-z_][A-Za-z0-9_]*", expr[i:])
            if m_word:
                word = m_word.group(0)
                i += len(word)

                # Опциональные скобки после слова с учётом вложенности
                has_parens = False
                if i < n and expr[i] == "(":
                    has_parens = True
                    depth = 1
                    j = i + 1
                    while j < n and depth > 0:
                        if expr[j] == "(":
                            depth += 1
                        elif expr[j] == ")":
                            depth -= 1
                        j += 1
                    if depth != 0:
                        raise ConfigSyntaxError(
                            f"Незакрытая скобка в выражении ${expr}$"
                        )
                    inner = expr[i + 1 : j - 1].strip()
                    i = j
                else:
                    inner = ""

                if word == "ord":
                    if has_parens and inner:
                        if inner in self.constants:
                            arg = self.constants[inner]
                        elif inner.startswith("q(") and inner.endswith(")"):
                            arg = inner[2:-1]
                        else:
                            raise ConfigSyntaxError(
                                f"Неподдерживаемый аргумент ord({inner}) "
                                f"в выражении ${expr}$"
                            )
                    else:
                        if not stack:
                            raise ConfigSyntaxError(
                                f"Недостаточно аргументов для ord в выражении ${expr}$"
                            )
                        arg = stack.pop()

                    if not isinstance(arg, str) or len(arg) != 1:
                        raise ConfigSyntaxError(
                            "Функция ord() ожидает строку из одного символа, "
                            f"получено: {arg!r}"
                        )
                    stack.append(ord(arg))
                elif word in self.constants:
                    stack.append(self.constants[word])
                else:
                    raise ConfigSyntaxError(
                        f"Неизвестный идентификатор '{word}' "
                        f"в константном выражении ${expr}$"
                    )
                continue

            raise ConfigSyntaxError(
                f"Неожиданный символ '{expr[i]}' в константном выражении ${expr}$"
            )

        if len(stack) != 1:
            raise ConfigSyntaxError(
                f"Некорректный стек после вычисления выражения ${expr}$: {stack}"
            )
        return stack[0]


def _format_toml_key(key: str) -> str:
    if re.fullmatch(r"[A-Za-z0-9_-]+", key):
        return key
    return f'"{key}"'


def _format_toml_value(val: Any) -> str:
    if isinstance(val, bool):
        return "true" if val else "false"
    if isinstance(val, int):
        return str(val)
    if isinstance(val, float):
        if val.is_integer() and "e" not in str(val).lower():
            return f"{val:.1f}"
        return repr(val)
    if isinstance(val, str):
        escaped = (
            val.replace("\\", "\\\\")
            .replace('"', '\\"')
            .replace("\n", "\\n")
            .replace("\t", "\\t")
            .replace("\r", "\\r")
        )
        return f'"{escaped}"'
    raise ConfigSyntaxError(
        f"Неподдерживаемый тип значения для TOML: {type(val).__name__}"
    )


def to_toml(data: dict[str, Any]) -> str:
    """Преобразует распарсенное дерево конфигураций в строку формата TOML."""
    lines: list[str] = []

    def emit_table(table: dict[str, Any], prefix: list[str]) -> None:
        scalars: list[tuple[str, Any]] = []
        tables: list[tuple[str, dict[str, Any]]] = []

        for k, v in table.items():
            if isinstance(v, dict):
                tables.append((k, v))
            else:
                scalars.append((k, v))

        if prefix:
            header = ".".join(_format_toml_key(p) for p in prefix)
            lines.append(f"[{header}]")

        for k, v in scalars:
            lines.append(f"{_format_toml_key(k)} = {_format_toml_value(v)}")

        for k, subtable in tables:
            if lines and lines[-1] != "":
                lines.append("")
            emit_table(subtable, prefix + [k])

    emit_table(data, [])
    return "\n".join(lines) + ("\n" if lines else "")


def translate(source: str) -> str:
    tokens = Lexer(source).tokenize()
    ast = Parser(tokens).parse_program()
    return to_toml(ast)


def main() -> int:
    source = sys.stdin.read()
    try:
        output = translate(source)
    except ConfigSyntaxError as exc:
        print(f"Синтаксическая ошибка: {exc}", file=sys.stderr)
        return 1
    sys.stdout.write(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())