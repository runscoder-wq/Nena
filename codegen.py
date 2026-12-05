"""Stage 4: walk the tree and write LLVM IR, which clang turns into an .exe.

Memory follows ownership, which the checker has already proved safe:
- every array and struct has one owner, and is freed ("dropped") when its owner's } is reached
- moving a value out of a variable leaves null behind, so that variable's } has nothing to drop
- a borrowed parameter receives the address of the caller's place, so nothing is copied or dropped
"""
import struct

from parser import (
    Append, Array, Assign, Binary, Block, Call, Field, If, Index, Let, Print, Return, Unary, Variable, While,
    is_array, is_counted,
)

LLVM_TYPES = {"int": "i64", "float": "double", "bool": "i1", "string": "ptr", None: "void"}

INSTRUCTIONS = {
    "+": "add", "-": "sub", "*": "mul",
    "==": "icmp eq", "!=": "icmp ne",
    "<": "icmp slt", "<=": "icmp sle", ">": "icmp sgt", ">=": "icmp sge",
}
FLOAT_INSTRUCTIONS = {
    "+": "fadd", "-": "fsub", "*": "fmul", "/": "fdiv", "%": "frem",
    "==": "fcmp oeq", "!=": "fcmp une",
    "<": "fcmp olt", "<=": "fcmp ole", ">": "fcmp ogt", ">=": "fcmp oge",
}


def llvm_type(type):
    return "ptr" if is_counted(type) else LLVM_TYPES[type]  # arrays and structs live elsewhere in memory


def holds_owned_items(array_type):
    """Whether an array's items are arrays or structs it owns. A plain {} has no item type, so owns nothing."""
    item_type = array_type[:-2]
    return item_type != "" and is_counted(item_type)


def size_of(type):
    """How many bytes one item of this type takes in an array."""
    return 1 if type == "bool" else 8


def text_constant(name, text):
    """Text stored inside the .exe, ending with a zero byte."""
    data = text.encode() + b"\0"
    escaped = "".join(chr(byte) if 32 <= byte < 127 and byte != ord("\\") else f"\\{byte:02X}" for byte in data)
    return f'{name} = private constant [{len(data)} x i8] c"{escaped}"'


# Included in every program.
# shortcut: __acrt_iob_func (how Windows finds stderr) is Windows only, replace it to support Linux or macOS.
RUNTIME = "\n".join([
    text_constant("@int_format", "%lld\n"),
    text_constant("@float_format", "%.15g\n"),
    text_constant("@true_text", "true"),
    text_constant("@false_text", "false"),
    text_constant("@divide_error", "runtime error on line %lld: cannot divide by zero\n"),
    text_constant("@index_error", "runtime error on line %lld: index %lld is outside the array (length %lld)\n"),
    text_constant("@memory_error", "runtime error: out of memory\n"),
]) + """

declare i32 @printf(ptr, ...)
declare i32 @puts(ptr)
declare i32 @strcmp(ptr, ptr)
declare i64 @llvm.fptosi.sat.i64.f64(double)
declare i32 @fprintf(ptr, ptr, ...)
declare ptr @__acrt_iob_func(i32)
declare void @exit(i32)
declare ptr @malloc(i64)
declare void @free(ptr)
declare void @llvm.memcpy.p0.p0.i64(ptr, ptr, i64, i1)

define internal void @fail(ptr %message, i64 %line, i64 %a, i64 %b) {
  %stderr = call ptr @__acrt_iob_func(i32 2)
  %printed = call i32 (ptr, ptr, ...) @fprintf(ptr %stderr, ptr %message, i64 %line, i64 %a, i64 %b)
  call void @exit(i32 1)
  unreachable
}

define internal i64 @divide(i64 %a, i64 %b, i64 %line) {
  switch i64 %b, label %normal [
    i64 0, label %zero
    i64 -1, label %minus_one
  ]
zero:
  call void @fail(ptr @divide_error, i64 %line, i64 0, i64 0)
  unreachable
minus_one:
  ; sdiv crashes on the smallest int divided by -1, so negate instead
  %negated = sub i64 0, %a
  ret i64 %negated
normal:
  %result = sdiv i64 %a, %b
  ret i64 %result
}

define internal i64 @remainder(i64 %a, i64 %b, i64 %line) {
  switch i64 %b, label %normal [
    i64 0, label %zero
    i64 -1, label %minus_one
  ]
zero:
  call void @fail(ptr @divide_error, i64 %line, i64 0, i64 0)
  unreachable
minus_one:
  ; srem crashes on the smallest int and -1, and the answer is always 0 anyway
  ret i64 0
normal:
  %result = srem i64 %a, %b
  ret i64 %result
}

define internal ptr @allocate(i64 %size) {
  ; malloc(0) may give back null, so ask for at least 1 byte
  %empty = icmp eq i64 %size, 0
  %bytes = select i1 %empty, i64 1, i64 %size
  %memory = call ptr @malloc(i64 %bytes)
  %failed = icmp eq ptr %memory, null
  br i1 %failed, label %full, label %ok
full:
  call void @fail(ptr @memory_error, i64 0, i64 0, i64 0)
  unreachable
ok:
  ret ptr %memory
}

define internal void @free_memory(ptr %memory) {
  %missing = icmp eq ptr %memory, null
  br i1 %missing, label %done, label %free
free:
  call void @free(ptr %memory)
  br label %done
done:
  ret void
}

; An array is three 8-byte slots: its length, how many items there is room for, and where the items are.
; The items sit side by side, each taking only the bytes its type needs.

define internal ptr @new_array(i64 %length, i64 %size) {
start:
  %array = call ptr @allocate(i64 24)
  store i64 %length, ptr %array
  %room_place = getelementptr i64, ptr %array, i64 1
  store i64 %length, ptr %room_place
  %empty = icmp eq i64 %length, 0
  br i1 %empty, label %done, label %make_room
make_room:
  %bytes = mul i64 %length, %size
  %memory = call ptr @allocate(i64 %bytes)
  br label %done
done:
  %items = phi ptr [ null, %start ], [ %memory, %make_room ]
  %items_place = getelementptr i64, ptr %array, i64 2
  store ptr %items, ptr %items_place
  ret ptr %array
}

define internal i64 @length(ptr %array) {
  %length = load i64, ptr %array
  ret i64 %length
}

define internal ptr @item(ptr %array, i64 %index, i64 %size) {
  %items_place = getelementptr i64, ptr %array, i64 2
  %items = load ptr, ptr %items_place
  %offset = mul i64 %index, %size
  %place = getelementptr i8, ptr %items, i64 %offset
  ret ptr %place
}

define internal ptr @checked_item(ptr %array, i64 %index, i64 %size, i64 %line) {
  %length = call i64 @length(ptr %array)
  ; "ult" sees a negative index as a huge number, so this catches both ends
  %inside = icmp ult i64 %index, %length
  br i1 %inside, label %ok, label %outside
outside:
  call void @fail(ptr @index_error, i64 %line, i64 %index, i64 %length)
  unreachable
ok:
  %place = call ptr @item(ptr %array, i64 %index, i64 %size)
  ret ptr %place
}

; Move the items of a full array to a space about twice as big.
define internal void @grow(ptr %array, i64 %size) {
  %length = call i64 @length(ptr %array)
  %double = mul i64 %length, 2
  %room = add i64 %double, 4
  %bytes = mul i64 %room, %size
  %new_items = call ptr @allocate(i64 %bytes)
  %items_place = getelementptr i64, ptr %array, i64 2
  %old_items = load ptr, ptr %items_place
  %used = mul i64 %length, %size
  call void @llvm.memcpy.p0.p0.i64(ptr %new_items, ptr %old_items, i64 %used, i1 false)
  call void @free_memory(ptr %old_items)
  %room_place = getelementptr i64, ptr %array, i64 1
  store i64 %room, ptr %room_place
  store ptr %new_items, ptr %items_place
  ret void
}

; Make an array one item longer and return where the new item goes.
define internal ptr @append(ptr %array, i64 %size) {
  %length = call i64 @length(ptr %array)
  %room_place = getelementptr i64, ptr %array, i64 1
  %room = load i64, ptr %room_place
  %full = icmp eq i64 %length, %room
  br i1 %full, label %grow, label %add
grow:
  call void @grow(ptr %array, i64 %size)
  br label %add
add:
  %new_length = add i64 %length, 1
  store i64 %new_length, ptr %array
  %place = call ptr @item(ptr %array, i64 %length, i64 %size)
  ret ptr %place
}
"""


class CodeGenerator:
    def __init__(self, structs):
        self.count = 0
        self.texts = []  # every piece of text in the program
        self.structs = {struct_node.name.text: struct_node for struct_node in structs}
        self.helpers = {}  # name of a drop or clone function -> its IR
        self.waiting = []  # drop and clone functions that are used but not written yet

    def function(self, node):
        """Return the LLVM IR for one function."""
        self.reserved = []  # memory for variables, written at the start of the function
        self.lines = []
        self.scopes = [[]]  # for each open { }, the place and type of every array or struct variable in it
        parameters = []
        for parameter in node.parameters:
            argument = f"%arg.{parameter.name.text}"
            if parameter.borrow:
                # A borrowed parameter is the address of the caller's place, so it is used straight from there.
                parameters.append(f"ptr {argument}")
                parameter.place = argument
            else:
                parameters.append(f"{llvm_type(parameter.type)} {argument}")
                self.create(parameter, argument)
        self.block(node.body)
        self.drop_variables(self.scopes[0])
        self.write("unreachable" if node.returns else "ret void")
        return "\n".join([
            f"define internal {llvm_type(node.returns)} @fn.{node.name.text}({', '.join(parameters)}) {{",
            *self.reserved,
            *self.lines,
            "}\n",
        ])

    def unique(self, name):
        self.count += 1
        return f"{name}{self.count}"

    def write(self, instruction):
        self.lines.append(f"  {instruction}")

    def emit(self, instruction):
        """Write an instruction and return the name that holds its result."""
        name = self.unique("%t")
        self.write(f"{name} = {instruction}")
        return name

    def reserve(self, name, type):
        """Reserve memory for a variable and return where it is."""
        place = self.unique(f"%{name}.")
        self.reserved.append(f"  {place} = alloca {type}")
        return place

    def label(self, name):
        """Mark a place in the code that can be jumped to."""
        self.lines.append(f"{name}:")

    def jump(self, label):
        self.write(f"br label %{label}")

    def jump_if(self, condition, yes, no):
        self.write(f"br i1 {condition}, label %{yes}, label %{no}")

    def create(self, node, value):
        """Create the variable for a Let or a Parameter."""
        node.place = self.reserve(node.name.text, llvm_type(node.type))
        self.write(f"store {llvm_type(node.type)} {value}, ptr {node.place}")
        if is_counted(node.type):
            self.scopes[-1].append((node.place, node.type))

    def helper(self, kind, type):
        """Return the name of the function that drops or clones a type, and arrange for it to be written."""
        name = f'@"{kind}.{type}"'
        if name not in self.helpers:
            self.helpers[name] = None
            self.waiting.append((kind, type))
        return name

    def drop(self, value, type):
        self.write(f"call void {self.helper('drop', type)}(ptr {value})")

    def drop_temporary(self, temporary):
        """Drop a value that was only made to be looked at, if there is one."""
        if temporary:
            self.drop(*temporary)

    def drop_variables(self, variables):
        for place, type in variables:
            self.drop(self.emit(f"load ptr, ptr {place}"), type)

    def block(self, statements):
        self.scopes.append([])
        for statement in statements:
            self.statement(statement)
        self.drop_variables(self.scopes.pop())

    def statement(self, node):
        if isinstance(node, Block):
            self.block(node.statements)
        elif isinstance(node, If):
            then, otherwise, end = self.unique("then"), self.unique("else"), self.unique("end")
            self.jump_if(self.expression(node.condition), then, otherwise)
            self.label(then)
            self.block(node.then)
            self.jump(end)
            self.label(otherwise)
            self.block(node.otherwise)
            self.jump(end)
            self.label(end)
        elif isinstance(node, While):
            loop, body, end = self.unique("loop"), self.unique("body"), self.unique("end")
            self.jump(loop)
            self.label(loop)
            self.jump_if(self.expression(node.condition), body, end)
            self.label(body)
            self.block(node.body)
            self.jump(loop)
            self.label(end)
        elif isinstance(node, Return):
            result = f"{llvm_type(node.value.type)} {self.take(node.value)}" if node.value else "void"
            for variables in self.scopes:
                self.drop_variables(variables)
            self.write(f"ret {result}")
            # LLVM allows nothing after ret, so any code that follows goes in a new block that never runs.
            self.label(self.unique("after"))
        elif isinstance(node, Call):
            result = self.call(node)
            if is_counted(node.type):
                self.drop(result, node.type)
        elif isinstance(node, Let):
            self.create(node, self.take(node.value))
        elif isinstance(node, Append):
            value = self.take(node.value)
            array, temporary = self.borrow(node.array)
            item_type = node.array.type[:-2]
            place = self.emit(f"call ptr @append(ptr {array}, i64 {size_of(item_type)})")
            self.write(f"store {llvm_type(item_type)} {value}, ptr {place}")
            self.drop_temporary(temporary)
        elif isinstance(node, Assign):
            self.assign(node)
        elif isinstance(node, Print):
            self.print(node.value.type, self.expression(node.value))

    def assign(self, node):
        value = self.take(node.value)
        target = node.target
        place, temporary = (target.created_by.place, None) if isinstance(target, Variable) else self.find_item(target)
        if node.operator:  # += and ++ combine the old value with the new one
            current = self.emit(f"load {llvm_type(target.type)}, ptr {place}")
            value = self.arithmetic(node.operator.text[0], target.type, current, value, node.operator.line)
        old = self.emit(f"load ptr, ptr {place}") if is_counted(target.type) else None
        self.write(f"store {llvm_type(target.type)} {value}, ptr {place}")
        if old:
            self.drop(old, target.type)
        self.drop_temporary(temporary)

    def print(self, type, value):
        if type == "bool":
            value = self.emit(f"select i1 {value}, ptr @true_text, ptr @false_text")
        if type in ("bool", "string"):
            self.emit(f"call i32 @puts(ptr {value})")
        else:
            self.emit(f"call i32 (ptr, ...) @printf(ptr @{type}_format, {llvm_type(type)} {value})")

    def take(self, node):
        """Write the code for a value that is handed to a new owner."""
        if isinstance(node, Variable) and is_counted(node.type):
            value = self.emit(f"load ptr, ptr {node.created_by.place}")
            self.write(f"store ptr null, ptr {node.created_by.place}")  # so the old owner's } drops nothing
            return value
        return self.expression(node)

    def expression(self, node):
        """Write the code for an expression and return where its value is."""
        text = node.token.text
        if isinstance(node, Binary):
            return self.binary(node)
        if isinstance(node, Unary):
            if text == "len":
                return self.length(node)
            if text == "clone":
                return self.clone(node)
            return self.unary(node)
        if isinstance(node, Variable):
            return self.emit(f"load {llvm_type(node.type)}, ptr {node.created_by.place}")
        if isinstance(node, Call):
            return self.call(node)
        if isinstance(node, Array):
            return self.new_array(node)
        if isinstance(node, (Index, Field)):
            return self.read_item(node)
        if node.type == "float":
            return "0x" + struct.pack(">d", float(text)).hex()  # the exact bits, so no precision is lost
        if node.type == "string":
            name = self.unique("@text")
            self.texts.append(text_constant(name, text[1:-1]))
            return name
        return text

    def binary(self, node):
        if node.token.text in ("&&", "||"):
            return self.and_or(node)
        left = self.expression(node.left)
        right = self.expression(node.right)
        return self.arithmetic(node.token.text, node.left.type, left, right, node.token.line)

    def arithmetic(self, operator, type, left, right, line):
        """Write "left operator right" for two values of the same type."""
        if type == "float":
            return self.emit(f"{FLOAT_INSTRUCTIONS[operator]} double {left}, {right}")
        if type == "string":
            # strcmp gives 0 when both texts are the same
            difference = self.emit(f"call i32 @strcmp(ptr {left}, ptr {right})")
            return self.emit(f"{INSTRUCTIONS[operator]} i32 {difference}, 0")
        if operator in ("/", "%"):
            function = "divide" if operator == "/" else "remainder"
            return self.emit(f"call i64 @{function}(i64 {left}, i64 {right}, i64 {line})")
        return self.emit(f"{INSTRUCTIONS[operator]} {llvm_type(type)} {left}, {right}")

    def and_or(self, node):
        """The right side only runs if the left side has not already decided the answer."""
        answer = self.reserve("answer", "i1")
        right, end = self.unique("right"), self.unique("end")
        left_value = self.expression(node.left)
        self.write(f"store i1 {left_value}, ptr {answer}")
        if node.token.text == "&&":
            self.jump_if(left_value, right, end)
        else:
            self.jump_if(left_value, end, right)
        self.label(right)
        self.write(f"store i1 {self.expression(node.right)}, ptr {answer}")
        self.jump(end)
        self.label(end)
        return self.emit(f"load i1, ptr {answer}")

    def unary(self, node):
        text = node.token.text
        value = self.expression(node.value)
        if text == "!":
            return self.emit(f"xor i1 {value}, true")
        if text == "-":
            return self.emit(f"fneg double {value}" if node.type == "float" else f"sub i64 0, {value}")
        if node.type == node.value.type:
            return value
        if text == "float":
            return self.emit(f"sitofp i64 {value} to double")
        # "sat" gives the nearest int when the float is too big to fit
        return self.emit(f"call i64 @llvm.fptosi.sat.i64.f64(double {value})")

    def call(self, node):
        if node.type == node.token.text:  # Point(3, 4) creates a Point
            return self.new_struct(node)
        arguments = []
        temporaries = []  # values made only to be lent, dropped after the call
        for parameter, argument in zip(node.parameters, node.arguments):
            if parameter.borrow:
                place, temporary = self.address(argument)
                arguments.append(f"ptr {place}")
                temporaries.append(temporary)
            else:
                # The called function owns this argument now, and drops it at its own }.
                arguments.append(f"{llvm_type(argument.type)} {self.take(argument)}")
        instruction = f"call {llvm_type(node.type)} @fn.{node.token.text}({', '.join(arguments)})"
        result = self.emit(instruction) if node.type else None
        if not node.type:
            self.write(instruction)  # no result to name
        for temporary in temporaries:
            self.drop_temporary(temporary)
        return result

    def address(self, node):
        """Return the address of a value to lend to a function, and what to drop after the call (or None)."""
        if isinstance(node, Variable):
            return node.created_by.place, None
        if isinstance(node, (Index, Field)):
            return self.find_item(node)
        value = self.expression(node)
        place = self.reserve("lent", llvm_type(node.type))
        self.write(f"store {llvm_type(node.type)} {value}, ptr {place}")
        return place, (value, node.type) if is_counted(node.type) else None

    def new_array(self, node):
        values = [self.take(item) for item in node.items]
        item_type = node.type[:-2]
        array = self.emit(f"call ptr @new_array(i64 {len(values)}, i64 {size_of(item_type)})")
        for number, value in enumerate(values):
            place = self.emit(f"call ptr @item(ptr {array}, i64 {number}, i64 {size_of(item_type)})")
            self.write(f"store {llvm_type(item_type)} {value}, ptr {place}")
        return array

    def new_struct(self, node):
        values = [self.take(argument) for argument in node.arguments]
        new = self.emit(f"call ptr @allocate(i64 {self.struct_size(node.type)})")
        for field, value in zip(self.structs[node.type].parameters, values):
            place = self.emit(f"getelementptr %struct.{node.type}, ptr {new}, i32 0, i32 {field.slot}")
            self.write(f"store {llvm_type(field.type)} {value}, ptr {place}")
        return new

    def struct_size(self, name):
        # The address of the second struct in a row that starts at 0 is the size of one.
        end = self.emit(f"getelementptr %struct.{name}, ptr null, i32 1")
        return self.emit(f"ptrtoint ptr {end} to i64")

    def borrow(self, node):
        """Return an array or struct to look at briefly, and what to drop afterwards (or None).

        One that has an owner stays alive while we look at it. One that was just made, by a call for example,
        has no owner, so it is dropped once we are done with it.
        """
        if isinstance(node, Variable):
            return self.emit(f"load ptr, ptr {node.created_by.place}"), None
        if isinstance(node, (Index, Field)):
            place, temporary = self.find_item(node)
            return self.emit(f"load ptr, ptr {place}"), temporary
        value = self.expression(node)
        return value, (value, node.type)

    def length(self, node):
        array, temporary = self.borrow(node.value)
        length = self.emit(f"call i64 @length(ptr {array})")
        self.drop_temporary(temporary)
        return length

    def clone(self, node):
        if not is_counted(node.type):
            return self.expression(node.value)  # a basic value is copied anyway
        original, temporary = self.borrow(node.value)
        copy = self.emit(f"call ptr {self.helper('clone', node.type)}(ptr {original})")
        self.drop_temporary(temporary)
        return copy

    def read_item(self, node):
        place, temporary = self.find_item(node)
        value = self.emit(f"load {llvm_type(node.type)}, ptr {place}")
        self.drop_temporary(temporary)
        return value

    def find_item(self, node):
        """Return where an array item or struct field is, and what to drop afterwards (or None)."""
        steps = []  # grid[1][2] and points[0].x have two steps
        while isinstance(node, (Index, Field)):
            steps.insert(0, node)
            node = node.owner
        owner, temporary = self.borrow(node)
        # Work out every index first: one could call a function that replaces an inner array.
        indexes = [self.expression(step.index) if isinstance(step, Index) else None for step in steps]
        place = None
        for step, index in zip(steps, indexes):
            if place:
                owner = self.emit(f"load ptr, ptr {place}")
            if isinstance(step, Field):
                place = self.emit(f"getelementptr %struct.{step.owner.type}, ptr {owner}, i32 0, i32 {step.field.slot}")
            else:
                place = self.emit(
                    f"call ptr @checked_item(ptr {owner}, i64 {index}, i64 {size_of(step.type)}, i64 {step.token.line})"
                )
        return place, temporary

    def drop_function(self, type):
        """Free an array or struct, and everything it owns. Null means it was moved away, so there is nothing to do."""
        lines = [
            f"define internal void {self.helper('drop', type)}(ptr %object) {{",
            "  %missing = icmp eq ptr %object, null",
            "  br i1 %missing, label %done, label %drop",
            "drop:",
        ]
        if is_array(type):
            item_type = type[:-2]
            if holds_owned_items(type):
                lines += [
                    "  %length = call i64 @length(ptr %object)",
                    "  br label %loop",
                    "loop:",
                    "  %i = phi i64 [ 0, %drop ], [ %next, %drop_item ]",
                    "  %more = icmp ult i64 %i, %length",
                    "  br i1 %more, label %drop_item, label %free_items",
                    "drop_item:",
                    "  %place = call ptr @item(ptr %object, i64 %i, i64 8)",
                    "  %inner = load ptr, ptr %place",
                    f"  call void {self.helper('drop', item_type)}(ptr %inner)",
                    "  %next = add i64 %i, 1",
                    "  br label %loop",
                    "free_items:",
                ]
            lines += [
                "  %items_place = getelementptr i64, ptr %object, i64 2",
                "  %items = load ptr, ptr %items_place",
                "  call void @free_memory(ptr %items)",
            ]
        else:
            for field in self.structs[type].parameters:
                if is_counted(field.type):
                    slot = field.slot
                    lines += [
                        f"  %place{slot} = getelementptr %struct.{type}, ptr %object, i32 0, i32 {slot}",
                        f"  %inner{slot} = load ptr, ptr %place{slot}",
                        f"  call void {self.helper('drop', field.type)}(ptr %inner{slot})",
                    ]
        return "\n".join(lines + ["  call void @free(ptr %object)", "  br label %done", "done:", "  ret void", "}\n"])

    def clone_function(self, type):
        """Make a full, separate copy of an array or struct, and of everything it owns."""
        lines = [f"define internal ptr {self.helper('clone', type)}(ptr %object) {{", "start:"]
        if is_array(type):
            item_type = type[:-2]
            size = size_of(item_type)
            lines += [
                "  %length = call i64 @length(ptr %object)",
                f"  %copy = call ptr @new_array(i64 %length, i64 {size})",
            ]
            if holds_owned_items(type):
                lines += [
                    "  br label %loop",
                    "loop:",
                    "  %i = phi i64 [ 0, %start ], [ %next, %copy_item ]",
                    "  %more = icmp ult i64 %i, %length",
                    "  br i1 %more, label %copy_item, label %done",
                    "copy_item:",
                    "  %from = call ptr @item(ptr %object, i64 %i, i64 8)",
                    "  %inner = load ptr, ptr %from",
                    f"  %inner_copy = call ptr {self.helper('clone', item_type)}(ptr %inner)",
                    "  %to = call ptr @item(ptr %copy, i64 %i, i64 8)",
                    "  store ptr %inner_copy, ptr %to",
                    "  %next = add i64 %i, 1",
                    "  br label %loop",
                    "done:",
                ]
            else:
                lines += [
                    "  %from = call ptr @item(ptr %object, i64 0, i64 0)",
                    "  %to = call ptr @item(ptr %copy, i64 0, i64 0)",
                    f"  %bytes = mul i64 %length, {size}",
                    "  call void @llvm.memcpy.p0.p0.i64(ptr %to, ptr %from, i64 %bytes, i1 false)",
                ]
        else:
            lines += [
                f"  %end = getelementptr %struct.{type}, ptr null, i32 1",
                "  %size = ptrtoint ptr %end to i64",
                "  %copy = call ptr @allocate(i64 %size)",
            ]
            for field in self.structs[type].parameters:
                slot = field.slot
                field_type = llvm_type(field.type)
                lines += [
                    f"  %from{slot} = getelementptr %struct.{type}, ptr %object, i32 0, i32 {slot}",
                    f"  %value{slot} = load {field_type}, ptr %from{slot}",
                ]
                value = f"%value{slot}"
                if is_counted(field.type):
                    lines.append(f"  %copy{slot} = call ptr {self.helper('clone', field.type)}(ptr %value{slot})")
                    value = f"%copy{slot}"
                lines += [
                    f"  %to{slot} = getelementptr %struct.{type}, ptr %copy, i32 0, i32 {slot}",
                    f"  store {field_type} {value}, ptr %to{slot}",
                ]
        return "\n".join(lines + ["  ret ptr %copy", "}\n"])


def generate(program):
    for struct_node in program.structs:
        for slot, field in enumerate(struct_node.parameters):
            field.slot = slot
    generator = CodeGenerator(program.structs)
    functions = [generator.function(function) for function in program.functions]
    # Writing one helper can call for another, like drop.Team calling drop.int[] for its scores.
    while generator.waiting:
        kind, type = generator.waiting.pop()
        write_helper = generator.drop_function if kind == "drop" else generator.clone_function
        generator.helpers[generator.helper(kind, type)] = write_helper(type)
    struct_types = [
        f"%struct.{s.name.text} = type {{ {', '.join(llvm_type(f.type) for f in s.parameters)} }}"
        for s in program.structs
    ]
    return "\n".join([
        *struct_types,
        RUNTIME,
        *generator.texts,
        *functions,
        *generator.helpers.values(),
        "define i32 @main() {",
        "  call void @fn.main()",
        "  ret i32 0",
        "}",
        "",
    ])
