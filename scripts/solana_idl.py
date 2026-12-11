"""Interpret instruction bytes using a Solana program's published Anchor interface."""

from hashlib import sha256
import re

from solders.pubkey import Pubkey

from evidence import B58


def instruction_bytes(encoded):
    if not isinstance(encoded, str) or len(encoded) > 16384:
        raise ValueError("Instruction data is unavailable.")
    value = 0
    for character in encoded:
        value = 58 * value + B58.index(character)
    return bytes(len(encoded) - len(encoded.lstrip("1"))) + value.to_bytes((value.bit_length() + 7) // 8, "big")


def discriminator(instruction):
    declared = instruction.get("discriminator")
    if declared is not None:
        if isinstance(declared, list) and 0 < len(declared) <= 32 and all(type(x) is int and 0 <= x < 256 for x in declared):
            return bytes(declared)
        return None
    name = instruction.get("name")
    if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", name):
        return None
    name = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1_\2", name)
    name = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", name).lower()
    return sha256(f"global:{name}".encode()).digest()[:8]


def account_roles(declarations, prefix=""):
    for account in declarations:
        name = prefix + account["name"]
        if "accounts" in account:
            yield from account_roles(account["accounts"], name + ".")
        else:
            yield name, account


class Arguments:
    def __init__(self, data, definitions):
        self.data = data
        self.offset = 0
        self.remaining_values = 4096
        self.definitions = {item["name"]: item["type"] for item in definitions}

    def take(self, size):
        end = self.offset + size
        if type(size) is not int or size < 0 or end > len(self.data):
            raise ValueError("The arguments exceed the instruction data.")
        result = self.data[self.offset:end]
        self.offset = end
        return result

    def unsigned(self, size):
        return int.from_bytes(self.take(size), "little")

    def fields(self, fields, depth):
        if all(isinstance(field, dict) and "name" in field for field in fields):
            return {field["name"]: self.value(field["type"], depth) for field in fields}
        return [self.value(field, depth) for field in fields]

    def value(self, kind, depth=0):
        self.remaining_values -= 1
        if depth >= 32 or self.remaining_values < 0:
            raise ValueError("The argument layout exceeds the supported decoding budget.")
        descend = depth + 1
        if isinstance(kind, str):
            integer = re.fullmatch(r"([ui])(8|16|32|64|128|256)", kind)
            if integer:
                width = int(integer[2])
                number = int.from_bytes(self.take(width // 8), "little", signed=integer[1] == "i")
                return str(number) if width >= 64 else number
            if kind in ("pubkey", "publicKey"):
                return str(Pubkey.from_bytes(self.take(32)))
            if kind == "bool":
                flag = self.unsigned(1)
                if flag in (0, 1):
                    return bool(flag)
            if kind in ("bytes", "string"):
                value = self.take(self.unsigned(4))
                return value.hex() if kind == "bytes" else value.decode("utf-8")
        if isinstance(kind, dict) and len(kind) == 1:
            form, subtype = next(iter(kind.items()))
            if form == "option":
                flag = self.unsigned(1)
                if flag == 0:
                    return None
                if flag == 1:
                    return self.value(subtype, descend)
            elif form in ("vec", "array"):
                item, size = (subtype, self.unsigned(4)) if form == "vec" else subtype
                if type(size) is int and 0 <= size <= 4096:
                    return [self.value(item, descend) for _ in range(size)]
            elif form == "defined":
                name = subtype["name"] if isinstance(subtype, dict) else subtype
                if isinstance(subtype, dict) and subtype.get("generics"):
                    raise ValueError("Generic argument types require a specialized definition.")
                definition = self.definitions[name]
                if definition["kind"] == "struct":
                    return self.fields(definition.get("fields", []), descend)
                if definition["kind"] == "enum":
                    variant = definition["variants"][self.unsigned(1)]
                    return {"variant": variant["name"], "values": self.fields(variant.get("fields", []), descend)}
                if definition["kind"] in ("alias", "type"):
                    return self.value(definition.get("value", definition.get("alias")), descend)
        raise ValueError("The published argument type is unsupported or invalid.")


def decode_instruction(encoded, accounts, program, interface):
    document = interface["definition"]
    try:
        data = instruction_bytes(encoded)
        matches = []
        for instruction in document["instructions"]:
            if not isinstance(instruction, dict) or not isinstance(instruction.get("name"), str):
                continue
            prefix = discriminator(instruction)
            if prefix is not None and data.startswith(prefix):
                matches.append((instruction, prefix))
        if len(matches) != 1:
            return None
        instruction, prefix = matches[0]
        roles = []
        for index, (name, declaration) in enumerate(account_roles(instruction.get("accounts", []))):
            if index >= 256:
                return None
            address = accounts[index]["address"] if index < len(accounts) else None
            optional = bool(declaration.get("optional", declaration.get("isOptional", False)))
            roles.append({"role": name, "index": index,
                          "address": None if optional and address == program else address,
                          "optional": optional})
    except (ValueError, TypeError, KeyError, RecursionError):
        return None
    decoded = {"instruction": instruction["name"], "source": interface["source"],
               "interface_sha256": interface["sha256"], "binding": interface["binding"], "roles": roles}
    decoded["accounts_status"] = "decoded" if all(role["address"] or role["optional"] for role in roles) else "incomplete"
    try:
        reader = Arguments(data[len(prefix):], document.get("types", []))
        arguments = reader.fields(instruction.get("args", []), 0)
        if reader.offset != len(reader.data):
            raise ValueError("The layout did not account for all instruction bytes.")
    except (ValueError, KeyError, TypeError, IndexError, RecursionError):
        decoded.update(arguments=None, arguments_status="unresolved")
    else:
        decoded.update(arguments=arguments, arguments_status="decoded")
    return decoded
