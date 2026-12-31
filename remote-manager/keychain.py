"""A single macOS Keychain item for the OpenAI API key."""
from contextlib import contextmanager
import ctypes as ct
import sys


class KeychainError(RuntimeError):
    pass


ITEM_NOT_FOUND = -25300
DUPLICATE_ITEM = -25299
SERVICE = "hejlab.remote-manager.openai"


class Keychain:
    def __init__(self):
        if sys.platform != "darwin":
            raise KeychainError("Saved secrets require macOS Keychain.")
        self.cf = ct.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
        self.sec = ct.CDLL("/System/Library/Frameworks/Security.framework/Security")
        pointer = ct.c_void_p
        size = ct.c_long
        self.cf.CFStringCreateWithCString.argtypes = [pointer, ct.c_char_p, ct.c_uint32]
        self.cf.CFStringCreateWithCString.restype = pointer
        self.cf.CFDataCreate.argtypes = [pointer, ct.c_char_p, size]
        self.cf.CFDataCreate.restype = pointer
        self.cf.CFDictionaryCreate.argtypes = [
            pointer, ct.POINTER(pointer), ct.POINTER(pointer), size, pointer, pointer
        ]
        self.cf.CFDictionaryCreate.restype = pointer
        self.cf.CFDataGetLength.argtypes = [pointer]
        self.cf.CFDataGetLength.restype = size
        self.cf.CFDataGetBytePtr.argtypes = [pointer]
        self.cf.CFDataGetBytePtr.restype = pointer
        self.cf.CFRelease.argtypes = [pointer]
        self.cf.CFRelease.restype = None
        self.sec.SecItemCopyMatching.argtypes = [pointer, ct.POINTER(pointer)]
        self.sec.SecItemAdd.argtypes = [pointer, ct.POINTER(pointer)]
        self.sec.SecItemUpdate.argtypes = [pointer, pointer]
        self.sec.SecItemDelete.argtypes = [pointer]

    def constant(self, name):
        framework = self.cf if name.startswith("kCF") else self.sec
        return ct.c_void_p.in_dll(framework, name).value

    @contextmanager
    def dictionary(self, attributes):
        owned = []
        try:
            entries = {}
            for name, value in attributes.items():
                if isinstance(value, bytes):
                    value = self.cf.CFDataCreate(None, value, len(value))
                    owned.append(value)
                elif isinstance(value, str):
                    value = self.cf.CFStringCreateWithCString(None, value.encode(), 0x08000100)
                    owned.append(value)
                entries[self.constant(name)] = value
            array = ct.c_void_p * len(entries)
            keys = ct.addressof(ct.c_byte.in_dll(self.cf, "kCFTypeDictionaryKeyCallBacks"))
            values = ct.addressof(ct.c_byte.in_dll(self.cf, "kCFTypeDictionaryValueCallBacks"))
            result = self.cf.CFDictionaryCreate(
                None, array(*entries.keys()), array(*entries.values()), len(entries), keys, values
            )
            if not result:
                raise KeychainError("Could not prepare a Keychain request.")
            owned.append(result)
            yield result
        finally:
            for value in reversed(owned):
                if value:
                    self.cf.CFRelease(value)

    def query(self):
        return {
            "kSecClass": self.constant("kSecClassGenericPassword"),
            "kSecAttrService": SERVICE,
            "kSecAttrAccount": "openai-api-key",
        }

    def read(self):
        result = ct.c_void_p()
        attrs = {**self.query(), "kSecReturnData": self.constant("kCFBooleanTrue")}
        with self.dictionary(attrs) as query:
            status = self.sec.SecItemCopyMatching(query, ct.byref(result))
        if status == ITEM_NOT_FOUND:
            return None
        if status:
            raise KeychainError(f"Keychain could not read the API key ({status}).")
        try:
            return ct.string_at(self.cf.CFDataGetBytePtr(result), self.cf.CFDataGetLength(result)).decode()
        finally:
            self.cf.CFRelease(result)

    def write(self, key):
        value = {"kSecValueData": key.encode()}
        with self.dictionary(self.query()) as query, self.dictionary(value) as changes:
            status = self.sec.SecItemUpdate(query, changes)
            if status == ITEM_NOT_FOUND:
                with self.dictionary({**self.query(), **value}) as item:
                    status = self.sec.SecItemAdd(item, None)
                if status == DUPLICATE_ITEM:
                    status = self.sec.SecItemUpdate(query, changes)
        if status:
            raise KeychainError(f"Keychain could not save the API key ({status}).")

    def remove(self):
        with self.dictionary(self.query()) as query:
            status = self.sec.SecItemDelete(query)
        if status not in (0, ITEM_NOT_FOUND):
            raise KeychainError(f"Keychain could not remove the API key ({status}).")
