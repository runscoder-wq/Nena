"""Stage 4: walk the tree and write LLVM IR, which clang turns into an .exe.

Arrays and structs are reference counted. The rule that keeps the counts right: expression() always hands
over one that has already been counted, so whoever receives it must store it or release it.
"""
import struct

from parser import (
    Append, Array, Assign, Binary, Call, Field, If, Index, Let, Print, Return, Unary, Variable, While, is_counted,
)

LLVM_TYPES = {"int": "i64", "float": "double", "bool": "i1", "str": "ptr", None: "void"}

INSTRUCTIONS = {
    "+": "add", "-": "sub", "*": "mul",
    "==": "icmp eq", "!=": "icmp ne",
    "<": "icmp slt", "<=": "icmp sle", ">": "icmp sgt", ">=": "icmp sge",
}
FLOAT_INSTRUCTIONS = {
    "+": "fadd", "-": "fsub", "*": "fmul", "/": "fdiv",
    "==": "fcmp oeq", "!=": "fcmp une",
    "<": "fcmp olt", "<=": "fcmp ole", ">": "fcmp ogt", ">=": "fcmp oge",
}


def llvm_type(type):
    return "ptr" if is_counted(type) else LLVM_TYPES[type]


def counted_first(type):
    """Sorting by this puts reference counted items in the first slots, where release looks for them."""
    return not is_counted(type)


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

; Arrays and structs are both a row of 8-byte slots:
;   slot 0: how many places use it
;   slot 1: how many items it has
;   slot 2: how many of those items are reference counted themselves (they always come first)
;   slot 3: how many items there is room for
;   slot 4: where the items are: in slot 5 on, until an array outgrows them and they move elsewhere
;   slot 5 on: the items

define internal ptr @allocate(i64 %slots) {
  %size = mul i64 %slots, 8
  %memory = call ptr @malloc(i64 %size)
  %failed = icmp eq ptr %memory, null
  br i1 %failed, label %full, label %ok
full:
  call void @fail(ptr @memory_error, i64 0, i64 0, i64 0)
  unreachable
ok:
  ret ptr %memory
}

define internal ptr @new_object(i64 %length, i64 %counted) {
  %slots = add i64 %length, 5
  %object = call ptr @allocate(i64 %slots)
  %room_place = getelementptr i64, ptr %object, i64 3
  store i64 %length, ptr %room_place
  %items_place = getelementptr i64, ptr %object, i64 4
  %first = call ptr @field(ptr %object, i64 0)
  store ptr %first, ptr %items_place
  store i64 1, ptr %object
  %length_place = getelementptr i64, ptr %object, i64 1
  store i64 %length, ptr %length_place
  %counted_place = getelementptr i64, ptr %object, i64 2
  store i64 %counted, ptr %counted_place
  ret ptr %object
}

define internal i64 @length(ptr %array) {
  %place = getelementptr i64, ptr %array, i64 1
  %length = load i64, ptr %place
  ret i64 %length
}

; For structs and new arrays, whose items have never moved.
define internal ptr @field(ptr %object, i64 %index) {
  %slot = add i64 %index, 5
  %place = getelementptr i64, ptr %object, i64 %slot
  ret ptr %place
}

define internal ptr @item(ptr %object, i64 %index) {
  %items_place = getelementptr i64, ptr %object, i64 4
  %items = load ptr, ptr %items_place
  %place = getelementptr i64, ptr %items, i64 %index
  ret ptr %place
}

; Free the items if they have moved out of the object.
define internal void @drop_items(ptr %object) {
  %items = call ptr @item(ptr %object, i64 0)
  %original = call ptr @field(ptr %object, i64 0)
  %moved = icmp ne ptr %items, %original
  br i1 %moved, label %drop, label %done
drop:
  call void @free(ptr %items)
  br label %done
done:
  ret void
}

; Move the items of a full array to a space about twice as big.
define internal void @grow(ptr %array) {
  %length = call i64 @length(ptr %array)
  %double = mul i64 %length, 2
  %room = add i64 %double, 4
  %new_items = call ptr @allocate(i64 %room)
  %old_items = call ptr @item(ptr %array, i64 0)
  %size = mul i64 %length, 8
  call void @llvm.memcpy.p0.p0.i64(ptr %new_items, ptr %old_items, i64 %size, i1 false)
  call void @drop_items(ptr %array)
  %room_place = getelementptr i64, ptr %array, i64 3
  store i64 %room, ptr %room_place
  %items_place = getelementptr i64, ptr %array, i64 4
  store ptr %new_items, ptr %items_place
  ret void
}

; Make an array one item longer and return where the new item goes.
define internal ptr @append(ptr %array, i64 %counted) {
  %length = call i64 @length(ptr %array)
  %room_place = getelementptr i64, ptr %array, i64 3
  %room = load i64, ptr %room_place
  %full = icmp eq i64 %length, %room
  br i1 %full, label %grow, label %add
grow:
  call void @grow(ptr %array)
  br label %add
add:
  %new_length = add i64 %length, 1
  %length_place = getelementptr i64, ptr %array, i64 1
  store i64 %new_length, ptr %length_place
  %counted_place = getelementptr i64, ptr %array, i64 2
  %old_counted = load i64, ptr %counted_place
  %new_counted = add i64 %old_counted, %counted
  store i64 %new_counted, ptr %counted_place
  %place = call ptr @item(ptr %array, i64 %length)
  ret ptr %place
}

define internal ptr @checked_item(ptr %array, i64 %index, i64 %line) {
  %length = call i64 @length(ptr %array)
  ; "ult" sees a negative index as a huge number, so this catches both ends
  %inside = icmp ult i64 %index, %length
  br i1 %inside, label %ok, label %outside
outside:
  call void @fail(ptr @index_error, i64 %line, i64 %index, i64 %length)
  unreachable
ok:
  %place = call ptr @item(ptr %array, i64 %index)
  ret ptr %place
}

define internal void @retain(ptr %object) {
  %count = load i64, ptr %object
  %more = add i64 %count, 1
  store i64 %more, ptr %object
  ret void
}

; shortcut: two structs that hold each other never reach zero, so they are never freed. Fix with a cycle collector.
; shortcut: this calls itself, so freeing a very long chain of structs can run out of stack. Fix with a to-do list.
define internal void @release(ptr %object) {
  %count = load i64, ptr %object
  %less = sub i64 %count, 1
  store i64 %less, ptr %object
  %unused = icmp eq i64 %less, 0
  br i1 %unused, label %clean_up, label %done
clean_up:
  %counted_place = getelementptr i64, ptr %object, i64 2
  %counted = load i64, ptr %counted_place
  br label %loop
loop:
  %i = phi i64 [ 0, %clean_up ], [ %next, %release_item ]
  %more = icmp ult i64 %i, %counted
  br i1 %more, label %release_item, label %free
release_item:
  %place = call ptr @item(ptr %object, i64 %i)
  %inner = load ptr, ptr %place
  call void @release(ptr %inner)
  %next = add i64 %i, 1
  br label %loop
free:
  call void @drop_items(ptr %object)
  call void @free(ptr %object)
  br label %done
done:
  ret void
}
"""


class CodeGenerator:
    def __init__(self):
        self.count = 0
        self.texts = []  # every piece of text in the program

    def function(self, node):
        """Return the LLVM IR for one function."""
        self.reserved = []  # memory for variables, written at the start of the function
        self.lines = []
        self.scopes = [[]]  # for each open { }, where its array and struct variables are
        parameters = []
        for parameter in node.parameters:
            argument = f"%arg.{parameter.name.text}"
            parameters.append(f"{llvm_type(parameter.type)} {argument}")
            self.create(parameter, argument)
        self.block(node.body)
        self.release_variables(self.scopes[0])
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
            self.scopes[-1].append(node.place)

    def release(self, array):
        self.write(f"call void @release(ptr {array})")

    def release_variables(self, places):
        for place in places:
            self.release(self.emit(f"load ptr, ptr {place}"))

    def block(self, statements):
        self.scopes.append([])
        for statement in statements:
            self.statement(statement)
        self.release_variables(self.scopes.pop())

    def statement(self, node):
        if isinstance(node, If):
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
            result = f"{llvm_type(node.value.type)} {self.expression(node.value)}" if node.value else "void"
            for places in self.scopes:
                self.release_variables(places)
            self.write(f"ret {result}")
            # LLVM allows nothing after ret, so any code that follows goes in a new block that never runs.
            self.label(self.unique("after"))
        elif isinstance(node, Call):
            result = self.call(node)
            if is_counted(node.type):
                self.release(result)
        elif isinstance(node, Let):
            self.create(node, self.expression(node.value))
        elif isinstance(node, Append):
            array, temporary = self.borrow(node.array)
            value = self.expression(node.value)
            place = self.emit(f"call ptr @append(ptr {array}, i64 {int(is_counted(node.value.type))})")
            self.write(f"store {llvm_type(node.value.type)} {value}, ptr {place}")
            if temporary:
                self.release(temporary)
        elif isinstance(node, Assign):
            self.assign(node)
        elif isinstance(node, Print):
            self.print(node.value.type, self.expression(node.value))

    def assign(self, node):
        value = self.expression(node.value)
        target = node.target
        place = target.created_by.place if isinstance(target, Variable) else self.find_item(target)[0]
        old = self.emit(f"load ptr, ptr {place}") if is_counted(target.type) else None
        self.write(f"store {llvm_type(target.type)} {value}, ptr {place}")
        if old:
            self.release(old)

    def print(self, type, value):
        if type == "bool":
            value = self.emit(f"select i1 {value}, ptr @true_text, ptr @false_text")
        if type in ("bool", "str"):
            self.emit(f"call i32 @puts(ptr {value})")
        else:
            self.emit(f"call i32 (ptr, ...) @printf(ptr @{type}_format, {llvm_type(type)} {value})")

    def expression(self, node):
        """Write the code for an expression and return where its value is."""
        text = node.token.text
        if isinstance(node, Binary):
            return self.and_or(node) if text in ("and", "or") else self.binary(node)
        if isinstance(node, Unary):
            return self.length(node) if text == "len" else self.unary(node)
        if isinstance(node, Variable):
            value = self.emit(f"load {llvm_type(node.type)}, ptr {node.created_by.place}")
            if is_counted(node.type):
                self.write(f"call void @retain(ptr {value})")
            return value
        if isinstance(node, Call):
            return self.call(node)
        if isinstance(node, Array):
            return self.new_object(node.items)
        if isinstance(node, (Index, Field)):
            return self.read_item(node)
        if node.type == "float":
            return "0x" + struct.pack(">d", float(text)).hex()  # the exact bits, so no precision is lost
        if node.type == "str":
            name = self.unique("@text")
            self.texts.append(text_constant(name, text[1:-1]))
            return name
        return text

    def binary(self, node):
        text = node.token.text
        left = self.expression(node.left)
        right = self.expression(node.right)
        if node.left.type == "float":
            return self.emit(f"{FLOAT_INSTRUCTIONS[text]} double {left}, {right}")
        if node.left.type == "str":
            # strcmp gives 0 when both texts are the same
            difference = self.emit(f"call i32 @strcmp(ptr {left}, ptr {right})")
            return self.emit(f"{INSTRUCTIONS[text]} i32 {difference}, 0")
        if text == "/":
            return self.emit(f"call i64 @divide(i64 {left}, i64 {right}, i64 {node.token.line})")
        return self.emit(f"{INSTRUCTIONS[text]} {llvm_type(node.left.type)} {left}, {right}")

    def and_or(self, node):
        """The right side only runs if the left side has not already decided the answer."""
        answer = self.reserve(node.token.text, "i1")
        right, end = self.unique("right"), self.unique("end")
        left_value = self.expression(node.left)
        self.write(f"store i1 {left_value}, ptr {answer}")
        if node.token.text == "and":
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
        if text == "not":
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
            return self.new_object(node.arguments)
        # The called function releases its array and struct arguments, like any other variable it has.
        arguments = ", ".join(f"{llvm_type(a.type)} {self.expression(a)}" for a in node.arguments)
        instruction = f"call {llvm_type(node.type)} @fn.{node.token.text}({arguments})"
        if node.type:
            return self.emit(instruction)
        self.write(instruction)  # no result to name

    def new_object(self, items):
        """Create an array or a struct."""
        values = [(item.type, self.expression(item)) for item in items]
        values.sort(key=lambda value: counted_first(value[0]))
        counted = sum(is_counted(type) for type, _ in values)
        new = self.emit(f"call ptr @new_object(i64 {len(values)}, i64 {counted})")
        for slot, (type, value) in enumerate(values):
            place = self.emit(f"call ptr @field(ptr {new}, i64 {slot})")
            self.write(f"store {llvm_type(type)} {value}, ptr {place}")
        return new

    def borrow(self, node):
        """Return an array or struct to look at briefly, and the same one again if it must be released afterwards.

        One that is in a variable stays alive while we look at it, so it needs no counting. This keeps loops fast.
        """
        if isinstance(node, Variable):
            return self.emit(f"load ptr, ptr {node.created_by.place}"), None
        array = self.expression(node)
        return array, array

    def length(self, node):
        array, temporary = self.borrow(node.value)
        length = self.emit(f"call i64 @length(ptr {array})")
        if temporary:
            self.release(temporary)
        return length

    def read_item(self, node):
        place, temporary = self.find_item(node)
        value = self.emit(f"load {llvm_type(node.type)}, ptr {place}")
        if is_counted(node.type):
            self.write(f"call void @retain(ptr {value})")
        if temporary:
            self.release(temporary)
        return value

    def find_item(self, node):
        """Return where an array item or struct field is, and what to release afterwards (or None)."""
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
                place = self.emit(f"call ptr @field(ptr {owner}, i64 {step.field.slot})")
            else:
                place = self.emit(f"call ptr @checked_item(ptr {owner}, i64 {index}, i64 {step.token.line})")
        return place, temporary


def generate(program):
    for struct_node in program.structs:
        fields = sorted(struct_node.parameters, key=lambda field: counted_first(field.type))
        for slot, field in enumerate(fields):
            field.slot = slot
    generator = CodeGenerator()
    functions = [generator.function(function) for function in program.functions]
    return "\n".join([
        RUNTIME,
        *generator.texts,
        *functions,
        "define i32 @main() {",
        "  call void @fn.main()",
        "  ret i32 0",
        "}",
        "",
    ])
