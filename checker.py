"""Stage 3: work out the type of every value, and reject programs that cannot work.

It also checks ownership. An array or struct has one owner, and handing it to a new owner moves it:
  "moved" remembers the variables that were given away, so using one again is an error.
"""
from dataclasses import fields, is_dataclass
from math import isinf

from lexer import CompileError, Token
from parser import (
    TYPES, Append, Array, Assign, Binary, Block, Call, Field, If, Index, Let, Literal, Print, Return, Unary, Variable,
    While, is_array, is_counted, is_place, root,
)

MAX_INT = 2**63 - 1
NUMBERS = ("int", "float")


def check(program):
    Checker().program(program)


class Checker:
    def program(self, program):
        # Collect every struct and function first, so they can be used before they are defined.
        self.functions = {}
        for item in program.structs + program.functions:
            create(item, self.functions)
        self.structs = {struct.name.text: struct for struct in program.structs}
        for struct in program.structs:
            fields_seen = {}
            for field in struct.parameters:
                create(field, fields_seen)

        main = self.functions.get("main")
        if main is None:
            raise CompileError("the program needs a 'main' function", 1, 1)
        if main.parameters or main.returns:
            fail("'main' must be written 'void main()'", main.name)

        for function in program.functions:
            self.function = function
            self.moved = {}  # id of a moved Let or Parameter -> the token where it was moved
            variables = {}
            for parameter in function.parameters:
                create(parameter, variables)
            self.block(function.body, variables)
            if function.returns and not always_returns(function.body):
                fail(f"function '{function.name.text}' can end without returning {function.returns}", function.name)

    def block(self, statements, variables):
        variables = dict(variables)  # a copy, so names created in this block disappear after it
        for statement in statements:
            self.statement(statement, variables)

    def branch(self, moved, statements, variables):
        """Check one path through the code. Return what is moved at its end, or None if it always returns."""
        self.moved = dict(moved)
        self.block(statements, variables)
        return None if always_returns(statements) else self.moved

    def condition(self, node, variables):
        if self.expression(node, variables) != "bool":
            fail(f"a condition must be bool, not {node.type}", node.token)

    def statement(self, node, variables):
        if isinstance(node, Block):
            self.block(node.statements, variables)
        elif isinstance(node, If):
            self.condition(node.condition, variables)
            start = self.moved
            ends = [self.branch(start, path, variables) for path in (node.then, node.otherwise)]
            ends = [end for end in ends if end is not None]
            # Moved on either path means it may be gone afterwards.
            self.moved = {key: token for end in ends for key, token in end.items()} if ends else start
        elif isinstance(node, While):
            # Check the loop twice, so a value moved in one round is caught when the next round uses it.
            start = self.moved
            for _ in range(2):
                self.condition(node.condition, variables)
                after_condition = self.moved
                end = self.branch(after_condition, node.body, variables)
                # The loop may run zero times or many, so whatever is moved anywhere counts.
                self.moved = {**start, **after_condition, **(end or {})}
                if end is None:  # the body always returns, so there is no next round
                    break
        elif isinstance(node, Return):
            found = self.take(node.value, variables) if node.value else None
            needed = self.function.returns
            if not fits(found, needed):
                name = self.function.name.text
                fail(f"'{name}' must return {needed or 'nothing'}, not {found or 'nothing'}", node.token)
        elif isinstance(node, Call):
            self.call(node, variables)
        elif isinstance(node, Append):
            # The value comes first, like in the compiled code, so append(a, f(a)) cannot take a away mid-append.
            found = self.take(node.value, variables)
            needed = type_of_items(self.expression(node.array, variables), "'append'", node.array.token)
            check_changeable(node.array)
            if not fits(found, needed):
                fail(f"this array holds {needed}, so it cannot take {found}", node.value.token)
        elif isinstance(node, Print):
            found = self.expression(node.value, variables)
            if is_counted(found):
                fail(f"cannot print {found}", node.value.token)
        elif isinstance(node, Let):
            # The value is checked before the name is added, so "int x = x;" is an error.
            found = self.take(node.value, variables)
            if not fits(found, node.type):
                fail(f"this holds {node.type}, so it cannot be set to {found}", node.name)
            create(node, variables)
            self.moved.pop(id(node), None)  # in a loop, this is a fresh variable each time round
        elif isinstance(node, Assign):
            found = self.take(node.value, variables)
            needed = self.target(node.target, node.operator, variables)
            if node.operator:
                found = binary_type(node.operator.text[0], needed, found, node.operator)
            if not fits(found, needed):
                fail(f"this holds {needed}, so it cannot be set to {found}", node.target.token)

    def target(self, node, operator, variables):
        """Check the place an assignment writes to, and return its type."""
        if isinstance(node, Variable) and not operator:
            # Replacing a whole variable does not read it, and gives it a value again if it was moved.
            node.created_by = find(node.token, variables)
            node.type = node.created_by.type
            check_changeable(node)
            self.moved.pop(id(node.created_by), None)
            return node.type
        found = self.expression(node, variables)
        check_changeable(node)
        return found

    def take(self, node, variables):
        """Check a value that is handed to a new owner, and return its type."""
        found = self.expression(node, variables)
        if is_counted(found) and is_place(node):
            if not isinstance(node, Variable):
                kind = "struct" if isinstance(node, Field) else "array"
                fail(f"cannot move this out of its {kind}, use clone() to copy it", node.token)
            if node.created_by.borrow:
                fail(f"'{node.token.text}' is borrowed, so it cannot be given away; use clone() to copy it", node.token)
            node.use = "move"
            self.moved[id(node.created_by)] = node.token
        return found

    def expression(self, node, variables):
        """Store the type of an expression on its node, and return it."""
        text = node.token.text
        if isinstance(node, Binary):
            left = self.expression(node.left, variables)
            right = self.expression(node.right, variables)
            node.type = binary_type(text, left, right, node.token)
        elif isinstance(node, Unary):
            found = self.expression(node.value, variables)
            if text == "len":
                if not is_array(found):
                    fail(f"'len' needs an array but found {found}", node.token)
                node.type = "int"
            elif text == "clone":
                node.type = found
            else:
                allowed = ("bool",) if text == "!" else NUMBERS
                if found not in allowed:
                    fail(f"'{text}' needs {' or '.join(allowed)} but found {found}", node.token)
                node.type = text if text in NUMBERS else found  # int(x) and float(x) change the type
        elif isinstance(node, Array):
            # An empty array has the type "[]", which fits any array type.
            item_type = self.take(node.items[0], variables) if node.items else ""
            for item in node.items[1:]:
                found = self.take(item, variables)
                if not fits(found, item_type):
                    fail(f"array items must all be {item_type}, but found {found}", item.token)
            node.type = f"{item_type}[]"
        elif isinstance(node, Index):
            # The index is checked first, because the compiled code works it out before reading the array.
            found = self.expression(node.index, variables)
            node.type = type_of_items(self.expression(node.owner, variables), "[ ]", node.token)
            if found != "int":
                fail(f"an index must be int, not {found}", node.index.token)
        elif isinstance(node, Field):
            owner_type = self.expression(node.owner, variables)
            struct_fields = self.structs[owner_type].parameters if owner_type in self.structs else []
            node.field = next((field for field in struct_fields if field.name.text == text), None)
            if node.field is None:
                fail(f"{owner_type} has no field '{text}'", node.token)
            node.type = node.field.type
        elif isinstance(node, Variable):
            node.created_by = find(node.token, variables)
            node.type = node.created_by.type
            if id(node.created_by) in self.moved:
                fail(f"'{text}' was moved on line {self.moved[id(node.created_by)].line}", node.token)
        elif isinstance(node, Call):
            self.call(node, variables)
            if node.type is None:
                fail(f"'{text}' does not return a value", node.token)
        elif isinstance(node, Literal):
            node.type = "bool" if node.token.kind == "name" else node.token.kind
            # The length test comes first because Python refuses to convert extremely long numbers.
            if node.type == "int" and (len(text) > len(str(MAX_INT)) or int(text) > MAX_INT):
                fail("number is too big for int", node.token)
            if node.type == "float" and isinf(float(text)):
                fail("number is too big for float", node.token)
        return node.type

    def call(self, node, variables):
        name = node.token.text
        if name not in self.functions:
            fail(f"unknown function '{name}'", node.token)
        function = self.functions[name]
        node.parameters = function.parameters
        needed, found = len(function.parameters), len(node.arguments)
        if needed != found:
            fail(f"wrong number of arguments for '{name}': needs {needed} but found {found}", node.token)
        for number, (parameter, argument) in enumerate(zip(function.parameters, node.arguments), 1):
            if parameter.borrow:
                found = self.expression(argument, variables)
            else:
                found = self.take(argument, variables)
            if parameter.borrow == "write":
                if not is_place(argument):
                    fail(f"argument {number} of '{name}' must be a variable, field or array item, "
                         f"because '{name}' changes it", argument.token)
                check_changeable(argument)
                if isinstance(root(argument), Variable):
                    root(argument).use = "write"
            if not fits(found, parameter.type):
                fail(f"argument {number} of '{name}' must be {parameter.type}, not {found}", argument.token)

        # A borrowed argument must stay as it is until the call starts, so the other arguments
        # cannot use one that is borrowed to be changed, or move or change one that is borrowed to be read.
        for number, (parameter, argument) in enumerate(zip(function.parameters, node.arguments), 1):
            borrowed = root(argument)
            if not parameter.borrow or not isinstance(borrowed, Variable):
                continue
            for other, other_argument in enumerate(node.arguments, 1):
                for variable, use in uses(other_argument) if other != number else []:
                    if variable is borrowed.created_by and (parameter.borrow == "write" or use != "read"):
                        action = "use" if parameter.borrow == "write" else "move or change"
                        fail(f"'{borrowed.token.text}' is borrowed by argument {number}, "
                             f"so argument {other} cannot {action} it", other_argument.token)
        node.type = function.returns


def check_changeable(place):
    """Reject a change to something borrowed with const."""
    start = root(place)
    if isinstance(start, Variable) and start.created_by.borrow == "read":
        fail(f"'{start.token.text}' is borrowed with const, so it cannot be changed", start.token)


def uses(node):
    """Every variable an expression uses, with how it uses it: "read", "move" or "write"."""
    if isinstance(node, Variable):
        return [(node.created_by, getattr(node, "use", "read"))]
    found = []
    for field in fields(node):
        value = getattr(node, field.name)
        for item in value if isinstance(value, list) else [value]:
            if is_dataclass(item) and not isinstance(item, Token):
                found += uses(item)
    return found


def binary_type(operator, left, right, token):
    """Return the type of "left operator right", or reject it. The token is where a mistake is reported."""
    if operator in ("==", "!="):
        allowed = TYPES
    elif operator in ("&&", "||"):
        allowed = ("bool",)
    else:
        allowed = NUMBERS
    if left != right or left not in allowed:
        fail(f"'{token.text}' does not work with {left} and {right}", token)
    return left if operator in ("+", "-", "*", "/", "%") else "bool"


def fits(found, needed):
    """Say whether a value of one type can go where another is needed. Only empty arrays are flexible."""
    if found == needed or found == "":
        return True
    return is_array(found) and is_array(needed) and fits(found[:-2], needed[:-2])


def type_of_items(array_type, user, token):
    if not is_array(array_type) or array_type == "[]":
        fail(f"{user} needs an array but found {array_type}", token)
    return array_type[:-2]


def always_returns(statements):
    return any(
        isinstance(node, Return)
        or isinstance(node, Block) and always_returns(node.statements)
        or isinstance(node, If) and always_returns(node.then) and always_returns(node.otherwise)
        for node in statements
    )


def create(node, names):
    if node.name.text in names:
        fail(f"'{node.name.text}' already exists", node.name)
    names[node.name.text] = node


def find(name, variables):
    if name.text not in variables:
        fail(f"unknown variable '{name.text}'", name)
    return variables[name.text]


def fail(message, token):
    raise CompileError(message, token.line, token.column)
