"""Stage 2: arrange the tokens into a tree that shows the program's structure.

program    = (struct | function)*
struct     = "struct" name "{" (type name ";")* "}"
function   = ("void" | type) name "(" parameters ")" block
parameters = ("const"? type "&"? name) separated by ","
block      = "{" statement* "}"
statement  = block
           | "if" "(" expression ")" block ("else" (block | if-statement))?
           | "while" "(" expression ")" block
           | "for" "(" simple? ";" expression? ";" simple? ")" block
           | "return" expression? ";"
           | "print" "(" expression ")" ";"
           | "append" "(" expression "," expression ")" ";"
           | simple ";"
simple     = type name "=" expression
           | call
           | place ("=" | "+=" | "-=" | "*=" | "/=" | "%=") expression
           | place ("++" | "--")
place      = name ("[" expression "]" | "." name)*
expression = values joined by the operators in PRECEDENCE
value      = single ("[" expression "]" | "." name)*
single     = number | text | "true" | "false" | name | call | "-" value | "!" value
           | ("int" | "float" | "len" | "clone") "(" expression ")" | "(" expression ")"
           | "{" expressions separated by "," "}"
call       = name "(" expressions separated by "," ")"
type       = ("int" | "float" | "bool" | "string" | name) ("[" "]")*
"""
from dataclasses import dataclass

from lexer import CompileError, Token

TYPES = {"int", "float", "bool", "string"}
KEYWORDS = TYPES | {
    "void", "struct", "const", "if", "else", "while", "for", "return", "print", "append", "len", "clone",
    "true", "false",
}
ASSIGNMENTS = ("=", "+=", "-=", "*=", "/=", "%=")

# Later rows are calculated first.
PRECEDENCE = [
    ("||",),
    ("&&",),
    ("==", "!=", "<", "<=", ">", ">="),
    ("+", "-"),
    ("*", "/", "%"),
]


def is_array(type):
    return type is not None and type.endswith("[]")  # such as "int[]"


def is_counted(type):
    """Arrays and structs are reference counted. The basic types are not."""
    return type is not None and type not in TYPES


def is_place(node):
    """A place holds a value that can be borrowed or changed: a variable, a field or an array item."""
    return isinstance(node, (Variable, Field, Index))


def root(node):
    """The variable a place starts from: "team" in team.players[0].name."""
    while isinstance(node, (Field, Index)):
        node = node.owner
    return node


# The checker adds to this tree for the code generator: "type" on every expression,
# "created_by" (the Let or Parameter) wherever a variable is used, and "parameters" on every call.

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
    type: str
    value: object
    borrow = None  # only parameters can be borrowed


@dataclass
class Assign:
    target: object  # a Variable, an Index or a Field
    operator: Token  # None for plain "=", or the "+=" or "++" that combines the old value with the new one
    value: object


@dataclass
class Block:
    statements: list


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
    value: object  # None for a plain "return;"


@dataclass
class Call:
    token: Token
    arguments: list


@dataclass
class Parameter:
    name: Token
    type: str
    borrow: str  # None, "read" for "const Player& p", or "write" for "Player& p"


@dataclass
class Function:
    name: Token
    parameters: list
    returns: str  # None for void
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

    def peek(self, distance):
        return self.tokens[min(self.position + distance, len(self.tokens) - 1)]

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
                self.expect("{")
                fields = []
                while not self.accept("}"):
                    type = self.type()
                    fields.append(Parameter(self.name(), type, None))
                    self.expect(";")
                structs.append(Struct(name, fields, name.text))
            else:
                returns = None if self.accept("void") else self.type()
                name = self.name()
                parameters = self.bracketed(self.parameter)
                functions.append(Function(name, parameters, returns, self.block()))
        known = {struct.name.text for struct in structs}
        for token in self.struct_types:
            if token.text not in known:
                raise CompileError(f"unknown type '{token.text}'", token.line, token.column)
        return Program(structs, functions)

    def parameter(self):
        read_only = self.accept("const")
        type = self.type()
        if self.accept("&"):
            borrow = "read" if read_only else "write"
        elif read_only:
            self.fail("'&'")
        else:
            borrow = None
        return Parameter(self.name(), type, borrow)

    def type(self):
        if self.at_name():
            self.struct_types.append(self.current)
        elif self.current.text not in TYPES:
            self.fail("a type")
        type = self.advance().text
        while self.accept("["):
            self.expect("]")
            type += "[]"
        return type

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
        token = self.current
        if token.text == "{":
            return Block(self.block())
        if self.accept("if"):
            condition = self.in_brackets()
            then = self.block()
            otherwise = []
            if self.accept("else"):
                otherwise = [self.statement()] if self.current.text == "if" else self.block()
            return If(condition, then, otherwise)
        if self.accept("while"):
            return While(self.in_brackets(), self.block())
        if self.accept("for"):
            return self.for_loop()

        if self.accept("return"):
            node = Return(token, None if self.current.text == ";" else self.expression())
        elif self.accept("print"):
            node = Print(self.in_brackets())
        elif self.accept("append"):
            self.expect("(")
            array = self.expression()
            self.expect(",")
            value = self.expression()
            self.expect(")")
            node = Append(array, value)
        else:
            node = self.simple()
        self.expect(";")
        return node

    def for_loop(self):
        """for (start; condition; step) { body }  becomes  { start; while (condition) { { body } step } }"""
        self.expect("(")
        start = [] if self.current.text == ";" else [self.simple()]
        self.expect(";")
        token = self.current
        condition = Literal(Token("name", "true", token.line, token.column))
        if token.text != ";":
            condition = self.expression()
        self.expect(";")
        step = [] if self.current.text == ")" else [self.simple()]
        self.expect(")")
        body = Block(self.block())  # its own block, so the step cannot see variables made inside it
        return Block(start + [While(condition, [body] + step)])

    def simple(self):
        """A statement that can also go in the brackets of a for loop."""
        if self.at_declaration():
            type = self.type()
            name = self.name()
            self.expect("=")
            return Let(name, type, self.expression())
        if self.at_call():
            return self.call()
        if not self.at_name():
            self.fail("a statement")
        target = self.value()
        token = self.current
        if self.accept("++") or self.accept("--"):
            return Assign(target, token, Literal(Token("int", "1", token.line, token.column)))
        if token.text not in ASSIGNMENTS:
            self.fail("'='")
        self.advance()
        return Assign(target, None if token.text == "=" else token, self.expression())

    def at_name(self):
        return self.current.kind == "name" and self.current.text not in KEYWORDS

    def at_call(self):
        return self.at_name() and self.peek(1).text == "("

    def at_declaration(self):
        """A declaration starts with a type: "int x", "Point p" or "Point[] ps"."""
        if self.current.text in TYPES:
            return True
        after = self.peek(1)
        is_name = after.kind == "name" and after.text not in KEYWORDS
        return self.at_name() and (is_name or after.text == "[" and self.peek(2).text == "]")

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
        if self.accept("-") or self.accept("!"):
            return Unary(token, self.value())
        if any(self.accept(name) for name in ("int", "float", "len", "clone")):
            return Unary(token, self.in_brackets())
        if token.text == "(":
            return self.in_brackets()
        if token.text == "{":
            return Array(token, self.bracketed(self.expression, "{", "}"))
        self.fail("a value")

    def in_brackets(self):
        self.expect("(")
        value = self.expression()
        self.expect(")")
        return value


def parse(tokens):
    return Parser(tokens).program()
