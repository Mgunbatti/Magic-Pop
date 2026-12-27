"""Read-only Silkroad PK2 archive reader with Blowfish decryption and universal text decoding."""
from __future__ import annotations

import codecs
import os
import struct
from collections import defaultdict, deque
from dataclasses import dataclass

try:
    from Crypto.Cipher import Blowfish
except ImportError:
    Blowfish = None

DEFAULT = "169841"
DEFAULT_BASE_KEY = bytes.fromhex("03 F8 E4 44 88 99 3F 64 FE 35")
KNOWN_KEYS = ("169841", "169842", "32767", "000000")
BASE = "server_dep/silkroad/textdata"
BLOCK = 2560
RECORD = struct.Struct("<B89s16xQIQ2x")
TEST_VECTOR = bytes.fromhex("d8da30cf32e671fc2b3af9c1b9e93811")
TURKISH_CHARS = set("ğüşöçıİĞÜŞÖÇ")


class KeyMismatch(ValueError):
    """Raised when the PK2 Blowfish key/base-key does not match the archive header."""


class BadArchive(ValueError):
    """Raised when the file is not a valid PK2 archive or has corrupt structure."""


def parse_hex_bytes(text: str, label: str = "Hex değer") -> bytes:
    cleaned = "".join(text.split())
    if not cleaned:
        return b""
    try:
        return bytes.fromhex(cleaned)
    except ValueError as exc:
        raise KeyMismatch(f"{label} geçerli hex formatında değil.") from exc


def swap_words(data: bytes) -> bytes:
    if len(data) % 8:
        raise BadArchive("Dizin bloğu eksik.")
    out = bytearray(len(data))
    for i in range(4):
        out[i::4] = data[3 - i :: 4]
    return bytes(out)


def make_cipher(key: str, base_key: bytes = DEFAULT_BASE_KEY):
    if Blowfish is None:
        raise ValueError("PyCryptodome bulunamadı. Kurulum için: py -m pip install pycryptodome")
    low = key.lower()
    if low.startswith("raw:"):
        raw = parse_hex_bytes(key[4:], "Ham anahtar")
        if not 4 <= len(raw) <= 56:
            raise KeyMismatch("Anahtar 4 ile 56 bayt arasında olmalı.")
        return Blowfish.new(raw, Blowfish.MODE_ECB)
    if low.startswith("hex:"):
        raw = parse_hex_bytes(key[4:], "Hex anahtar")
    else:
        raw = key.encode("utf-8")
    if not 4 <= len(raw) <= 56:
        raise KeyMismatch("Anahtar 4 ile 56 bayt arasında olmalı.")
    mask = (base_key or b"").ljust(56, b"\0")
    actual = bytes(a ^ b for a, b in zip(raw, mask))
    return Blowfish.new(actual, Blowfish.MODE_ECB)


def check_bytes(cipher) -> bytes:
    return swap_words(cipher.encrypt(swap_words(b"Joymax Pack File")))


def self_test() -> str:
    actual = check_bytes(make_cipher(DEFAULT))
    if actual != TEST_VECTOR:
        raise ValueError("Blowfish öz testi başarısız. Okuma durduruldu.")
    return actual.hex()


@dataclass(frozen=True, slots=True)
class Entry:
    path: str
    offset: int
    size: int

    @property
    def name(self) -> str:
        return self.path.rsplit("/", 1)[-1]

    @property
    def folder(self) -> str:
        return self.path.rpartition("/")[0]


class Archive:
    """Read-only PK2 archive reader. Directory blocks are read once; files are streamed."""

    def __init__(self, stream, key: str = DEFAULT, progress=None, base_key: bytes = DEFAULT_BASE_KEY):
        self.file = stream
        self.size = os.fstat(stream.fileno()).st_size
        self.progress = progress or (lambda text: None)
        self.seen: set[int] = set()
        self.pending: deque[tuple[str, int]] = deque()
        self.files: dict[str, Entry] = {}
        self.names: defaultdict[str, list[Entry]] = defaultdict(list)
        self.scanned = False
        self.cipher = None
        self.key_label = "şifresiz"

        if self.size < 256:
            raise BadArchive("Dosya PK2 değil veya başlık eksik.")
        header = self.read(0, 256)
        if header[:30].split(b"\0", 1)[0].strip().lower() != b"joymax file manager!" or header[34] not in (0, 1):
            raise BadArchive("Dosya PK2 değil.")
        self.version = int.from_bytes(header[30:34], "little")
        self.encrypted = bool(header[34])

        if self.encrypted:
            expected = header[35:38]
            cipher = make_cipher(key, base_key)
            if check_bytes(cipher)[:3] == expected:
                self.cipher = cipher
                if key == DEFAULT and base_key == DEFAULT_BASE_KEY:
                    self.key_label = f"varsayılan ({DEFAULT})"
                else:
                    self.key_label = "özel anahtar"
            elif key == DEFAULT and base_key == DEFAULT_BASE_KEY:
                for candidate in KNOWN_KEYS[1:]:
                    probe = make_cipher(candidate, DEFAULT_BASE_KEY)
                    if check_bytes(probe)[:3] == expected:
                        self.cipher = probe
                        self.key_label = f"otomatik ({candidate})"
                        break
            if self.cipher is None:
                raise KeyMismatch(
                    "Bu sunucu farklı anahtar kullanıyor."
                    if key == DEFAULT and base_key == DEFAULT_BASE_KEY
                    else "Anahtar veya taban maskesi tutmadı."
                )

        self.progress("Metin klasörü aranıyor…")
        path, offset = "", 256
        for part in (*BASE.split("/"), None):
            children = self.directory(path, offset)
            if part is None or part not in children:
                break
            path, offset = children[part]

    def bounds(self, pos: int, size: int) -> None:
        if pos < 0 or size < 0 or pos + size > self.size:
            raise BadArchive(f"Konum dosya sonunu aşıyor ({pos} + {size} bayt).")

    def read(self, pos: int, size: int) -> bytes:
        self.bounds(pos, size)
        self.file.seek(pos)
        data = self.file.read(size)
        if len(data) != size:
            raise BadArchive("Dosya beklenenden kısa.")
        return data

    def directory(self, parent: str, pos: int) -> dict[str, tuple[str, int]]:
        children: dict[str, tuple[str, int]] = {}
        while pos and pos not in self.seen:
            if pos < 256:
                raise BadArchive("Geçersiz dizin konumu.")
            self.seen.add(pos)
            data = self.read(pos, BLOCK)
            if self.cipher:
                data = swap_words(self.cipher.decrypt(swap_words(data)))
            last_link = 0
            for kind, raw, start, size, link in RECORD.iter_unpack(data):
                last_link = link
                if kind == 0:
                    continue
                if kind not in (1, 2):
                    raise BadArchive("Dizin kaydı bozuk veya anahtar tutmadı.")
                name = raw.split(b"\0", 1)[0].decode("cp949", "replace").casefold()
                if not name or name in (".", ".."):
                    continue
                if len(parent) + len(name) > 4096:
                    raise BadArchive("Geçersiz klasör derinliği.")
                path = parent + "/" + name if parent else name
                self.bounds(start, BLOCK if kind == 1 else size)
                if kind == 1:
                    if not start:
                        raise BadArchive("Geçersiz klasör konumu.")
                    children[name] = (path, start)
                    self.pending.append((path, start))
                elif path not in self.files:
                    item = Entry(path, start, size)
                    self.files[path] = item
                    self.names[name].append(item)
            # Boş da olsa yalnızca 20. kaydın bağlantısı geçerli.
            pos = last_link
        return children

    def scan(self) -> None:
        if not self.scanned:
            self.progress("Diğer klasörlerde dosya adları aranıyor…")
            while self.pending:
                path, start = self.pending.popleft()
                if start not in self.seen:
                    self.directory(path, start)
            self.scanned = True

    def lookup(self, name: str, folder: str = BASE) -> Entry | None:
        rel = name.replace("\\", "/").casefold().strip().strip('"').lstrip("./")
        leaf = rel.rsplit("/", 1)[-1]
        for path in (BASE + "/" + leaf, folder + "/" + rel, rel, folder + "/" + leaf):
            if path in self.files:
                return self.files[path]
        self.scan()
        matches = self.names.get(leaf)
        return matches[0] if matches else None

    def lookup_all(self, name: str) -> list[Entry]:
        self.scan()
        leaf = name.replace("\\", "/").casefold().strip().strip('"').rsplit("/", 1)[-1]
        return list(self.names.get(leaf, ()))

    def matching(self, starts) -> list[Entry]:
        def wanted(e: Entry) -> bool:
            return e.name.startswith(starts) and e.name.endswith(".txt")

        preferred = [e for e in self.files.values() if e.folder == BASE and wanted(e)]
        if preferred:
            return preferred
        self.scan()
        return [e for e in self.files.values() if wanted(e)]

    def matching_in_folder(self, starts, folder: str = BASE) -> list[Entry]:
        def wanted(e: Entry) -> bool:
            return e.name.startswith(starts) and e.name.endswith(".txt")

        preferred = [e for e in self.files.values() if e.folder == folder and wanted(e)]
        if preferred:
            return preferred
        self.scan()
        return [e for e in self.files.values() if wanted(e)]

    def chunks(self, entry: Entry, skip: int = 0):
        for i in range(skip, entry.size, 65536):
            yield self.read(entry.offset + i, min(65536, entry.size - i))

    def detect_encoding(self, entry: Entry) -> tuple[str, int]:
        if entry.size == 0:
            return "utf-8", 0
        sample = self.read(entry.offset, min(4096, entry.size))
        if sample.startswith(codecs.BOM_UTF16_LE):
            return "utf-16-le", 2
        if sample.startswith(codecs.BOM_UTF16_BE):
            return "utf-16-be", 2
        if sample.startswith(codecs.BOM_UTF8):
            return "utf-8", 3
        if len(sample) >= 4:
            even = sample[0::2]
            odd = sample[1::2]
            even_zero = even.count(0) / len(even)
            odd_zero = odd.count(0) / len(odd)
            if odd_zero > 0.30 and even_zero < 0.05:
                return "utf-16-le", 0
            if even_zero > 0.30 and odd_zero < 0.05:
                return "utf-16-be", 0
        # Stream-check UTF-8 across the full entry.
        decoder = codecs.getincrementaldecoder("utf-8")()
        try:
            for chunk in self.chunks(entry):
                decoder.decode(chunk)
            decoder.decode(b"", final=True)
            return "utf-8", 0
        except UnicodeDecodeError:
            pass
        # Distinguish cp949 (Korean) vs cp1254 (Turkish ANSI).
        try:
            cp949_text = sample.decode("cp949")
            has_hangul = any("\uac00" <= ch <= "\ud7a3" for ch in cp949_text)
            if has_hangul:
                return "cp949", 0
        except UnicodeDecodeError:
            # cp949 failed strictly -> likely single-byte Turkish ANSI (cp1254)
            return "cp1254", 0
        # Neither had Hangul; check if cp1254 produces Turkish letters cleanly.
        cp1254_text = sample.decode("cp1254", "replace")
        if any(ch in TURKISH_CHARS for ch in cp1254_text):
            return "cp1254", 0
        return "cp949", 0

    def looks_like_text(self, entry: Entry) -> bool:
        """Return True if an entry (even with *enc.txt name) contains readable text."""
        if entry.size == 0:
            return False
        encoding, skip = self.detect_encoding(entry)
        sample = self.read(entry.offset + skip, min(2048, max(0, entry.size - skip)))
        if not sample:
            return False
        text = sample.decode(encoding, "replace")
        if not text:
            return False
        bad = sum(1 for ch in text if ch == "\ufffd" or (ord(ch) < 32 and ch not in "\t\r\n"))
        if bad / len(text) > 0.08:
            return False
        return "\t" in text or "\n" in text or ".txt" in text.lower()

    def lines(self, entry: Entry):
        """Stream decoded non-empty, non-comment lines with universal encoding detection."""
        encoding, skip = self.detect_encoding(entry)
        decoder = codecs.getincrementaldecoder(encoding)("replace")
        rest, dropping = "", False
        for chunk in self.chunks(entry, skip):
            parts = (rest + decoder.decode(chunk)).split("\n")
            rest = parts.pop()
            for line in parts:
                if dropping:
                    dropping = False
                    continue
                line = line.rstrip("\r").replace("\x00", "")
                if line.strip() and not line.lstrip().startswith("//"):
                    yield line
            if len(rest) > 1024 * 1024 or dropping:
                if not dropping:
                    yield "\ufffd"
                dropping = True
                rest = ""
        rest = (rest + decoder.decode(b"", final=True)).rstrip("\r").replace("\x00", "")
        if not dropping and rest.strip() and not rest.lstrip().startswith("//"):
            yield rest
