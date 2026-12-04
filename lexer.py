"""Stage 1: cut the source text into tokens (the "words" of the language)."""
import re
from dataclasses import dataclass


class CompileError(Exception):
    """A mistake in the user's program, with the place it happened."""

    def __init__(self, message, line, column):
        super().__init__(message)
        self.line = line
        self.column = column


@dataclass
class Token:
    kind: str  # "int", "float", "str", "name", "symbol" or "end"
    text: str
    line: int
    column: int


TOKEN = re.compile(
    r"(?P<newline>\n)"
    r"|(?P<space>[ \t\r]+)"
    r"|(?P<float>[0-9]+\.[0-9]+)"
    r"|(?P<int>[0-9]+)"
    r'|(?P<str>"[^"\n]*")'
    r"|(?P<name>[A-Za-z_][A-Za-z0-9_]*)"
    r"|(?P<symbol>->|==|!=|<=|>=|[-+*/=<>(){}\[\],:.])"
)


def tokenize(source):
    tokens = []
    position = 0
    line = 1
    line_start = 0
    while position < len(source):
        column = position - line_start + 1
        match = TOKEN.match(source, position)
        if not match and source[position] == '"':
            raise CompileError("text is missing its closing quote", line, column)
        if not match:
            raise CompileError(f"unexpected character '{source[position]}'", line, column)
        position = match.end()
        if match.lastgroup == "newline":
            line += 1
            line_start = position
        elif match.lastgroup != "space":
            tokens.append(Token(match.lastgroup, match.group(), line, column))
    tokens.append(Token("end", "end of file", line, position - line_start + 1))
    return tokens
