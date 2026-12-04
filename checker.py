"""Stage 3: work out the type of every value, and reject programs that cannot work."""
from math import isinf

from lexer import CompileError
from parser import (
    TYPES, Append, Array, Assign, Binary, Call, Field, If, Index, Let, Literal, Print, Return, Unary, Variable, While,
    is_array, is_counted,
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
            fields = {}
            for field in struct.parameters:
                create(field, fields)

        main = self.functions.get("main")
        if main is None:
            raise CompileError("the program needs a 'main' function", 1, 1)
        if main.parameters or main.returns:
            fail("'main' cannot have parameters or return a value", main.name)

        for function in program.functions:
            self.function = function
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

    def statement(self, node, variables):
        if isinstance(node, (If, While)):
            if self.expression(node.condition, variables) != "bool":
                fail(f"a condition must be bool, not {node.condition.type}", node.condition.token)
            if isinstance(node, If):
                self.block(node.then, variables)
                self.block(node.otherwise, variables)
            else:
                self.block(node.body, variables)
        elif isinstance(node, Return):
            found = self.expression(node.value, variables) if node.value else None
            needed = self.function.returns
            if not fits(found, needed):
                name = self.function.name.text
                fail(f"'{name}' must return {needed or 'nothing'}, not {found or 'nothing'}", node.token)
        elif isinstance(node, Call):
            self.call(node, variables)
        elif isinstance(node, Append):
            needed = type_of_items(self.expression(node.array, variables), "'append'", node.array.token)
            found = self.expression(node.value, variables)
            if not fits(found, needed):
                fail(f"this array holds {needed}, so it cannot take {found}", node.value.token)
        else:
            # The value is checked before the name is added, so "let x = x" is an error.
            value_type = self.expression(node.value, variables)
            if isinstance(node, Let):
                node.type = node.written_type or value_type
                if not fits(value_type, node.type):
                    fail(f"this holds {node.type}, so it cannot be set to {value_type}", node.name)
                if "[]" in node.type:
                    fail("an empty array needs a type, like 'let a: [int] = []'", node.value.token)
                create(node, variables)
            elif isinstance(node, Assign):
                needed = self.expression(node.target, variables)
                if not fits(value_type, needed):
                    fail(f"this holds {needed}, so it cannot be set to {value_type}", node.target.token)
            elif isinstance(node, Print) and is_counted(value_type):
                fail(f"cannot print {value_type}", node.value.token)

    def expression(self, node, variables):
        """Store the type of an expression on its node, and return it."""
        text = node.token.text
        if isinstance(node, Binary):
            left = self.expression(node.left, variables)
            right = self.expression(node.right, variables)
            if text in ("==", "!="):
                allowed = TYPES
            elif text in ("and", "or"):
                allowed = ("bool",)
            else:
                allowed = NUMBERS
            if left != right or left not in allowed:
                fail(f"'{text}' does not work with {left} and {right}", node.token)
            node.type = left if text in ("+", "-", "*", "/") else "bool"
        elif isinstance(node, Unary):
            found = self.expression(node.value, variables)
            if text == "len":
                if not is_array(found):
                    fail(f"'len' needs an array but found {found}", node.token)
                node.type = "int"
            else:
                allowed = ("bool",) if text == "not" else NUMBERS
                if found not in allowed:
                    fail(f"'{text}' needs {' or '.join(allowed)} but found {found}", node.token)
                node.type = text if text in NUMBERS else found  # int(x) and float(x) change the type
        elif isinstance(node, Array):
            # An empty array has the type "[]", which fits any array type.
            item_type = self.expression(node.items[0], variables) if node.items else ""
            for item in node.items[1:]:
                found = self.expression(item, variables)
                if not fits(found, item_type):
                    fail(f"array items must all be {item_type}, but found {found}", item.token)
            node.type = f"[{item_type}]"
        elif isinstance(node, Index):
            node.type = type_of_items(self.expression(node.owner, variables), "[ ]", node.token)
            found = self.expression(node.index, variables)
            if found != "int":
                fail(f"an index must be int, not {found}", node.index.token)
        elif isinstance(node, Field):
            owner_type = self.expression(node.owner, variables)
            fields = self.structs[owner_type].parameters if owner_type in self.structs else []
            node.field = next((field for field in fields if field.name.text == text), None)
            if node.field is None:
                fail(f"{owner_type} has no field '{text}'", node.token)
            node.type = node.field.type
        elif isinstance(node, Variable):
            node.created_by = find(node.token, variables)
            node.type = node.created_by.type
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
        needed, found = len(function.parameters), len(node.arguments)
        if needed != found:
            fail(f"wrong number of arguments for '{name}': needs {needed} but found {found}", node.token)
        for number, (parameter, argument) in enumerate(zip(function.parameters, node.arguments), 1):
            found = self.expression(argument, variables)
            if not fits(found, parameter.type):
                fail(f"argument {number} of '{name}' must be {parameter.type}, not {found}", argument.token)
        node.type = function.returns


def fits(found, needed):
    """Say whether a value of one type can go where another is needed. Only empty arrays are flexible."""
    if found == needed or found == "":
        return True
    return is_array(found) and is_array(needed) and fits(found[1:-1], needed[1:-1])


def type_of_items(array_type, user, token):
    if not is_array(array_type) or array_type == "[]":
        fail(f"{user} needs an array but found {array_type}", token)
    return array_type[1:-1]


def always_returns(statements):
    return any(
        isinstance(node, Return)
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
