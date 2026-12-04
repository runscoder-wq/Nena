"""Stage 2: arrange the tokens into a tree that shows the program's structure.

program    = (struct | function)*
struct     = "struct" name "{" parameters "}"
function   = "fn" name "(" parameters ")" ("->" type)? block
parameters = (name ":" type) separated by ","
block      = "{" statement* "}"
statement  = "print" "(" expression ")"
           | "append" "(" expression "," expression ")"
           | "let" name (":" type)? "=" expression
           | name ("[" expression "]" | "." name)* "=" expression
           | "if" expression block ("else" (block | if-statement))?
           | "while" expression block
           | "return" expression?
           | call
expression = values joined by the operators in PRECEDENCE
value      = single ("[" expression "]" | "." name)*
single     = number | text | "true" | "false" | name | call
           | "-" value | "not" comparison | ("int" | "float" | "len")? "(" expression ")"
           | "[" expressions separated by "," "]"
call       = name "(" expressions separated by "," ")"
type       = "int" | "float" | "bool" | "str" | "[" type "]" | name
"""
from dataclasses import dataclass

from lexer import CompileError, Token

TYPES = {"int", "float", "bool", "str"}
KEYWORDS = TYPES | {
    "fn", "struct", "let", "print", "append", "len", "if", "else", "while", "return", "true", "false", "and", "or", "not",
}

# Later rows are calculated first.
PRECEDENCE = [
    ("or",),
    ("and",),
    ("==", "!=", "<", "<=", ">", ">="),
    ("+", "-"),
    ("*", "/"),
]
COMPARISON = 2  # the row "not" applies to, so "not a == b" means "not (a == b)"


def is_array(type):
    return type is not None and type.startswith("[")  # such as "[int]"


def is_counted(type):
    """Arrays and structs are reference counted. The basic types are not."""
    return type is not None and type not in TYPES


# The checker adds two things to this tree for the code generator:
# "type" on every expression and Let, and "created_by" (the Let or Parameter) wherever a variable is used.

@dataclass
class Literal:
    token: Token


@dataclass
class Variable:
    token: Token


@dataclass
class Unary:
    token: Token
    value: object


@dataclass
class Binary:
    token: Token
    left: object
    right: object


@dataclass
class Array:
    token: Token
    items: list


@dataclass
class Index:
    token: Token
    owner: object  # the array
    index: object


@dataclass
class Field:
    token: Token
    owner: object  # the struct


@dataclass
class Print:
    value: object


@dataclass
class Append:
    array: object
    value: object


@dataclass
class Let:
    name: Token
    written_type: str  # None if the type is worked out from the value
    value: object


@dataclass
class Assign:
    target: object  # a Variable, an Index or a Field
    value: object


@dataclass
class If:
    condition: object
    then: list
    otherwise: list


@dataclass
class While:
    condition: object
    body: list


@dataclass
class Return:
    token: Token
    value: object  # None for a plain "return"


@dataclass
class Call:
    token: Token
    arguments: list


@dataclass
class Parameter:
    name: Token
    type: str


@dataclass
class Function:
    name: Token
    parameters: list
    returns: str  # None if it does not return a value
    body: list


# Has the same first three parts as Function, because Point(3, 4) is checked like a function call.
@dataclass
class Struct:
    name: Token
    parameters: list
    returns: str


@dataclass
class Program:
    structs: list
    functions: list


class Parser:
    def __init__(self, tokens):
        self.tokens = tokens
        self.position = 0
        self.struct_types = []  # every place a struct is used as a type

    @property
    def current(self):
        return self.tokens[self.position]

    def advance(self):
        token = self.current
        self.position += 1
        return token

    def accept(self, text):
        """Move past the token if it matches, and say whether it did."""
        if self.current.text != text:
            return False
        self.advance()
        return True

    def expect(self, text):
        if not self.accept(text):
            self.fail(f"'{text}'")

    def fail(self, expected):
        token = self.current
        raise CompileError(f"expected {expected} but found '{token.text}'", token.line, token.column)

    def program(self):
        structs = []
        functions = []
        while self.current.kind != "end":
            if self.accept("struct"):
                name = self.name()
                structs.append(Struct(name, self.bracketed(self.parameter, "{", "}"), name.text))
                continue
            self.expect("fn")
            name = self.name()
            parameters = self.bracketed(self.parameter)
            returns = self.type() if self.accept("->") else None
            functions.append(Function(name, parameters, returns, self.block()))
        known = {struct.name.text for struct in structs}
        for token in self.struct_types:
            if token.text not in known:
                raise CompileError(f"unknown type '{token.text}'", token.line, token.column)
        return Program(structs, functions)

    def parameter(self):
        name = self.name()
        self.expect(":")
        return Parameter(name, self.type())

    def type(self):
        if self.accept("["):
            item_type = self.type()
            self.expect("]")
            return f"[{item_type}]"
        if self.at_name():
            self.struct_types.append(self.current)
        elif self.current.text not in TYPES:
            self.fail("a type")
        return self.advance().text

    def bracketed(self, read_item, opening="(", closing=")"):
        """Read items separated by commas, inside brackets."""
        self.expect(opening)
        items = []
        while not self.accept(closing):
            if items:
                self.expect(",")
            items.append(read_item())
        return items

    def block(self):
        self.expect("{")
        statements = []
        while not self.accept("}"):
            statements.append(self.statement())
        return statements

    def statement(self):
        if self.accept("print"):
            return Print(self.in_brackets())
        if self.accept("let"):
            name = self.name()
            written_type = self.type() if self.accept(":") else None
            self.expect("=")
            return Let(name, written_type, self.expression())
        if self.accept("append"):
            self.expect("(")
            array = self.expression()
            self.expect(",")
            value = self.expression()
            self.expect(")")
            return Append(array, value)
        if self.accept("if"):
            condition = self.expression()
            then = self.block()
            otherwise = []
            if self.accept("else"):
                otherwise = [self.statement()] if self.current.text == "if" else self.block()
            return If(condition, then, otherwise)
        if self.accept("while"):
            return While(self.expression(), self.block())
        token = self.current
        if self.accept("return"):
            return Return(token, None if self.current.text == "}" else self.expression())
        if self.at_call():
            return self.call()
        if self.at_name():
            target = self.value()
            self.expect("=")
            return Assign(target, self.expression())
        self.fail("a statement")

    def at_name(self):
        return self.current.kind == "name" and self.current.text not in KEYWORDS

    def at_call(self):
        return self.at_name() and self.tokens[self.position + 1].text == "("

    def call(self):
        return Call(self.name(), self.bracketed(self.expression))

    def name(self):
        if not self.at_name():
            self.fail("a name")
        return self.advance()

    def expression(self, row=0):
        if row == len(PRECEDENCE):
            return self.value()
        left = self.expression(row + 1)
        while self.current.text in PRECEDENCE[row]:
            operator = self.advance()
            left = Binary(operator, left, self.expression(row + 1))
        return left

    def value(self):
        value = self.single_value()
        while self.current.text in ("[", "."):
            token = self.advance()
            if token.text == ".":
                value = Field(self.name(), value)
            else:
                value = Index(token, value, self.expression())
                self.expect("]")
        return value

    def single_value(self):
        token = self.current
        if token.kind in TYPES or token.text in ("true", "false"):
            return Literal(self.advance())
        if self.at_call():
            return self.call()
        if self.at_name():
            return Variable(self.advance())
        if self.accept("-"):
            return Unary(token, self.value())
        if self.accept("not"):
            return Unary(token, self.expression(COMPARISON))
        if self.accept("int") or self.accept("float") or self.accept("len"):
            return Unary(token, self.in_brackets())
        if token.text == "[":
            return Array(token, self.bracketed(self.expression, "[", "]"))
        if token.text == "(":
            return self.in_brackets()
        self.fail("a value")

    def in_brackets(self):
        self.expect("(")
        value = self.expression()
        self.expect(")")
        return value


def parse(tokens):
    return Parser(tokens).program()
