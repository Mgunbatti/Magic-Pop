"""Magic Pop Oran Okuyucu • Python 3.10+ / Tkinter / PyCryptodome.

Yerel, salt okunur PK2 tarayıcı. Başlatmak için python MagicPopOranOkuyucu.py
"""
from __future__ import annotations

import codecs
import csv
import math
import os
import queue
import re
import struct
import sys
import threading
from collections import defaultdict, deque
from dataclasses import dataclass, field
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog, ttk

try:
    from Crypto.Cipher import Blowfish
except ImportError:
    Blowfish = None

TITLE = "Magic Pop Oran Okuyucu"
WARNING = ("Bu oranlar istemci dosyasından okundu. Zar sunucuda atılır, "
           "sunucu farklı oran kullanıyor olabilir.")
NOTE = "Derece ve mühür etiketleri eşya kodundan çıkarılır. Kart tahminleri sabit, bağımsız çekiliş varsayar."
MISSING = "bulunamadı"
DEFAULT = "169841"
BASE = "server_dep/silkroad/textdata"
LIMIT = 10000
BLOCK = 2560
RECORD = struct.Struct("<B89s16xQIQ2x")
TEST_VECTOR = bytes.fromhex("d8da30cf32e671fc2b3af9c1b9e93811")


class KeyMismatch(ValueError):
    pass


class BadArchive(ValueError):
    pass


def swap_words(data):
    if len(data) % 8:
        raise BadArchive("Dizin bloğu eksik.")
    out = bytearray(len(data))
    for i in range(4):
        out[i::4] = data[3-i::4]
    return bytes(out)


def make_cipher(key):
    if Blowfish is None:
        raise ValueError("PyCryptodome bulunamadı. Kurulum için py -m pip install pycryptodome")
    raw = key.encode("utf-8")
    if not 4 <= len(raw) <= 56:
        raise KeyMismatch("Anahtar 4 ile 56 bayt arasında olmalı.")
    mask = bytes.fromhex("03 F8 E4 44 88 99 3F 64 FE 35").ljust(56, b"\0")
    actual = bytes(a ^ b for a, b in zip(raw, mask))
    return Blowfish.new(actual, Blowfish.MODE_ECB)


def check_bytes(cipher):
    return swap_words(cipher.encrypt(swap_words(b"Joymax Pack File")))


def self_test():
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
    def name(self):
        return self.path.rsplit("/", 1)[-1]


class Archive:
    """Dosya içerikleri için yalnız aralıklı okumalar. Dizin blokları bir kez okunur."""

    def __init__(self, stream, key, progress=None):
        self.file = stream
        self.size = os.fstat(stream.fileno()).st_size
        self.progress = progress or (lambda text: None)
        self.seen = set()
        self.pending = deque()
        self.files = {}
        self.names = defaultdict(list)
        self.scanned = False
        self.cipher = None
        if self.size < 256:
            raise BadArchive("Dosya PK2 değil veya başlık eksik.")
        header = self.read(0, 256)
        if header[:30].split(b"\0", 1)[0].strip().lower() != b"joymax file manager!" or header[34] not in (0, 1):
            raise BadArchive("Dosya PK2 değil.")
        self.version = int.from_bytes(header[30:34], "little")
        if header[34]:
            self.cipher = make_cipher(key)
            if check_bytes(self.cipher)[:3] != header[35:38]:
                raise KeyMismatch("Bu sunucu farklı anahtar kullanıyor" if key == DEFAULT else "Anahtar tutmadı.")
        self.progress("Metin klasörü aranıyor…")
        path, offset = "", 256
        for part in (*BASE.split("/"), None):
            children = self.directory(path, offset)
            if part is None or part not in children:
                break
            path, offset = children[part]

    def bounds(self, pos, size):
        if pos < 0 or size < 0 or pos + size > self.size:
            raise BadArchive(f"Konum dosya sonunu aşıyor ({pos} + {size} bayt).")

    def read(self, pos, size):
        self.bounds(pos, size)
        self.file.seek(pos)
        data = self.file.read(size)
        if len(data) != size:
            raise BadArchive("Dosya beklenenden kısa.")
        return data

    def directory(self, parent, pos):
        children = {}
        while pos and pos not in self.seen:
            if pos < 256:
                raise BadArchive("Geçersiz dizin konumu.")
            self.seen.add(pos)
            data = self.read(pos, BLOCK)
            if self.cipher:
                data = swap_words(self.cipher.decrypt(swap_words(data)))
            for kind, raw, start, size, link in RECORD.iter_unpack(data):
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
            pos = link
        return children

    def scan(self):
        if not self.scanned:
            self.progress("Diğer klasörlerde dosya adları aranıyor…")
            while self.pending:
                path, start = self.pending.popleft()
                if start not in self.seen:
                    self.directory(path, start)
            self.scanned = True

    def lookup(self, name, folder=BASE):
        rel = name.replace("\\", "/").casefold().strip().strip('"').lstrip("./")
        leaf = rel.rsplit("/", 1)[-1]
        for path in (BASE+"/"+leaf, folder+"/"+rel, rel, folder+"/"+leaf):
            if path in self.files:
                return self.files[path]
        self.scan()
        matches = self.names.get(leaf)
        return matches[0] if matches else None

    def matching(self, starts):
        def wanted(e):
            return e.name.startswith(starts) and e.name.endswith(".txt")
        preferred = [e for e in self.files.values() if e.path.rpartition("/")[0] == BASE and wanted(e)]
        if preferred:
            return preferred
        self.scan()
        return [e for e in self.files.values() if wanted(e)]

    def chunks(self, entry, skip=0):
        for i in range(skip, entry.size, 65536):
            yield self.read(entry.offset + i, min(65536, entry.size - i))

    def lines(self, entry):
        """BOM yoksa UTF-8 geçerliliğini akışta sınar, cp949'a döner."""
        mark = self.read(entry.offset, min(3, entry.size))
        if mark.startswith(codecs.BOM_UTF16_LE):
            encoding, skip = "utf-16-le", 2
        elif mark.startswith(codecs.BOM_UTF8):
            encoding, skip = "utf-8", 3
        else:
            encoding, skip = "utf-8", 0
            decoder = codecs.getincrementaldecoder(encoding)()
            try:
                for chunk in self.chunks(entry):
                    decoder.decode(chunk)
                decoder.decode(b"", final=True)
            except UnicodeDecodeError:
                encoding = "cp949"
        decoder = codecs.getincrementaldecoder(encoding)("replace")
        rest, dropping = "", False
        for chunk in self.chunks(entry, skip):
            parts = (rest + decoder.decode(chunk)).split("\n")
            rest = parts.pop()
            for line in parts:
                if dropping:
                    dropping = False
                    continue
                line = line.rstrip("\r")
                if line.strip() and not line.lstrip().startswith("//"):
                    yield line
            if len(rest) > 1024 * 1024 or dropping:
                if not dropping:
                    yield "\ufffd"
                dropping = True
                rest = ""
        rest = (rest + decoder.decode(b"", final=True)).rstrip("\r")
        if not dropping and rest.strip() and not rest.lstrip().startswith("//"):
            yield rest


def average(rate):
    return LIMIT / rate if rate else None


def cards50(rate):
    if not rate:
        return None
    return 1 if rate == LIMIT else math.ceil(math.log(0.5) / math.log1p(-rate / LIMIT))


def decimal(value, digits=2):
    return f"{value:.{digits}f}".rstrip("0").rstrip(".").replace(".", ",")


def percentage(rate):
    return "%" + decimal(rate / 100) if rate else "çıkmaz"


def plain(text):
    return text.casefold().replace("i\u0307", "i").replace("ı", "i")


def parse_blue(raw):
    if raw.lower() in ("", "xxx", "0"):
        return "", {}
    labels = []
    stats = {}
    for token in re.findall(r"<([^<>]+)>", raw):
        m = re.fullmatch(r"M:(strv?|intv?),\s*[-+]?\d+,\s*([+-]?\d{1,9})", token, re.I)
        plus = re.fullmatch(r"O:(\d{1,9})", token, re.I)
        if m:
            stat, value = m[1][:3].upper(), int(m[2])
            stats[stat] = value
            labels.append(f"{value} {stat}")
        elif plus:
            labels.append(f"+{int(plus[1])}")
        else:
            labels.append(f"<{token}>")
    return " · ".join(labels) or raw, stats


def classify(code, stats):
    c = code.upper()
    degree_match = re.search(r"(?:^|_)(\d{2})(?:_[ABC]_RARE)?$", c)
    if not degree_match:
        degree_match = re.search(r"_(\d{2})(?:_|$)", c)
    degree = int(degree_match[1]) if degree_match else None
    seal = ""
    for suffix, label in (("_A_RARE", "Star"), ("_B_RARE", "Moon"), ("_C_RARE", "Sun")):
        if c.endswith(suffix):
            seal = "Nova" if label == "Star" and degree is not None and degree >= 11 else label
    category = ""
    if "NASRUN_UNIQUE" in c:
        category = "S Devil"
    elif "AMALRUN_UNIQUE" in c:
        category = "S Angel"
    elif "GOLDDRAGONFLAG" in c:
        category = "Gold Dragon Flag"
        if "STR" in stats and "INT" in stats:
            category += f" {stats['STR']}/{stats['INT']}"
    elif "STONE" in c and re.search(r"_(?:LUCK|LUCKY)(?:_|$)", c):
        category = "Luck taşı"
    elif "STONE" in c and re.search(r"_(?:STEADY|SOLID)(?:_|$)", c):
        category = "Steady taşı"
    return degree, seal, category


@dataclass(slots=True)
class Reward:
    active: bool
    group: int
    item_id: int
    rate: int
    quantity: int
    gacha_id: int
    raw_blue: str
    extra: tuple[str, ...] = ()
    uncertain: bool = False
    name: str = ""
    code: str = ""
    level: int | None = None
    degree: int | None = None
    seal: str = ""
    category: str = ""
    blue: str = ""
    search: str = ""

    @property
    def notice(self):
        return "ek oran var, kesin değil" if self.uncertain else ""

    @property
    def extras(self):
        return "  ".join(f"{i}={v or '∅'}" for i, v in enumerate(self.extra, 15))

    def resolve(self, items, names):
        self.code, key, self.level = items.get(self.item_id, ("", "", None))
        self.name = names.get(key) or self.code or f"ID {self.item_id}"
        self.blue, stats = parse_blue(self.raw_blue)
        self.degree, self.seal, self.category = classify(self.code, stats)
        self.search = plain(" ".join((self.name, self.code, self.category, self.seal, self.blue,
                                      self.notice, str(self.item_id), str(self.gacha_id))))

    @property
    def label(self):
        if self.category.startswith("Gold Dragon Flag"):
            return self.category
        if self.category in ("S Devil", "S Angel") and self.category not in self.name:
            return self.category + " · " + self.name
        return self.name


@dataclass(slots=True)
class Report:
    rows: list[Reward] = field(default_factory=list)
    skipped: int = 0
    warnings: list[str] = field(default_factory=list)
    source: str = ""
    version: int = 0
    path: str = ""
    blocks: int = 0

    def warn(self, message):
        if message not in self.warnings:
            self.warnings.append(message)

    @property
    def loss_total(self):
        return sum(r.rate for r in self.rows if r.group == 2 and r.active)

    def loss_text(self):
        if not any(r.group == 2 for r in self.rows):
            return "Kaybetme ödülü bu tabloda yok."
        total = self.loss_total
        return (f"Kaybetme seti · Aktif toplam  %{decimal(total / 100)}  ({total} / 10000)"
                + ("   •   Toplam 10000 değil!" if total != LIMIT else ""))


def parse_reward(line):
    fields = [part.strip() for part in line.split("\t")]
    if len(fields) < 9 or any("\ufffd" in s or len(s) > 20 for s in fields[:6]):
        raise ValueError
    service, group, ident, rate, qty, gacha = map(int, fields[:6])
    if (service not in (0, 1) or group not in (1, 2) or not 0 <= rate <= LIMIT
            or ident <= 0 or qty < 0 or gacha < 0):
        raise ValueError
    extra = tuple(fields[15:20]) if len(fields) >= 20 else ()
    uncertain = any(not s.isdecimal() or s.lstrip("0") != str(rate).lstrip("0") for s in extra[1:])
    return Reward(bool(service), group, ident, rate, qty, gacha, fields[8], extra, uncertain)


def table_rows(archive, entries, report, kind, visited):
    """Yalnız listede açıkça belirtilen alt dosyaları takip eder."""
    work = deque(entries)
    while work:
        entry = work.popleft()
        if entry.path in visited:
            continue
        visited.add(entry.path)
        if kind == "item" and entry.name.endswith("enc.txt"):
            report.warn("itemdata şifreli. Çözülemeyen eşyalar ID ile gösteriliyor.")
            continue
        archive.progress(f"Okunuyor · {entry.name}")
        try:
            for line in archive.lines(entry):
                ref = line.strip().strip('"')
                if "\t" not in ref and ref.lower().endswith(".txt"):
                    if kind == "item" and ref.casefold().endswith("enc.txt"):
                        report.warn("itemdata şifreli. Çözülemeyen eşyalar ID ile gösteriliyor.")
                        continue
                    linked = archive.lookup(ref, entry.path.rpartition("/")[0])
                    if linked is None:
                        report.warn(f"{ref[:90]} bulunamadı.")
                    elif linked.path not in visited:
                        work.append(linked)
                else:
                    yield line.split("\t")
        except (OSError, UnicodeError) as exc:
            report.warn(f"{entry.name} okunamadı ({type(exc).__name__}).")


def item_table(archive, wanted, report):
    root = archive.lookup("itemdata.txt")
    if not root:
        if archive.matching("itemdata") and any(
                name.startswith("itemdata") and name.endswith("enc.txt") for name in archive.names):
            report.warn("itemdata şifreli. Ödüller ID ile gösteriliyor.")
        else:
            report.warn("itemdata.txt bulunamadı. Ödüller ID ile gösteriliyor.")
        return {}
    items = {}
    for row in table_rows(archive, [root], report, "item", set()):
        try:
            if len(row) < 6:
                raise ValueError
            ident = int(row[1])
            if ident not in wanted:
                continue
            code = row[2].strip()
            key = row[5].strip().upper()
            if not code or "\ufffd" in code:
                raise ValueError
            level = int(row[33]) if len(row) > 33 and row[33].strip().isdecimal() else None
            if ident not in items or row[0].strip() == "1":
                items[ident] = (code, key if key.startswith("SN_") else "", level)
        except (ValueError, IndexError):
            report.skipped += 1
    if not items:
        report.warn("itemdata okunamadı. Ödüller ID ile gösteriliyor.")
    elif len(items) < len(wanted):
        report.warn(f"{len(wanted)-len(items)} farklı eşya ID’si itemdata içinde bulunamadı.")
    return items


LATIN = re.compile(r"[A-Za-zÀ-ÖØ-öø-ɏ]")


def item_name(row, column):
    priority = (12, 8) if column == 1 else (13,) if column == 2 else ()
    for idx in (*priority, *range(column+1, len(row))):
        if idx >= len(row):
            continue
        name = row[idx].strip()
        if (name.casefold() in ("", "0", "xxx", "null") or name.upper().startswith("SN_")
                or "\ufffd" in name):
            continue
        if idx in priority or LATIN.search(name):
            return name
    return ""


def name_table(archive, items, report):
    remaining = {key for _, key, _ in items.values() if key}
    if not remaining:
        return {}
    names, visited = {}, set()
    for prefix in (("textdata_object", "textdata_equip"), "textdata", None):
        if prefix is None:
            archive.scan()
            candidates = [e for e in archive.files.values()
                          if e.name.startswith("textdata") and e.name.endswith(".txt")
                          and e.path not in visited]
        else:
            candidates = archive.matching(prefix)
        for row in table_rows(archive, candidates, report, "name", visited):
            idx = next((i for i, field in enumerate(row) if field.strip().upper().startswith("SN_")), None)
            if idx is None:
                continue
            key = row[idx].strip().upper()
            if key in remaining:
                value = item_name(row, idx)
                if value:
                    names[key] = value
                    remaining.remove(key)
                    if not remaining:
                        return names
    if remaining:
        report.warn(f"{len(remaining)} ad bulunamadı. Eşya kodu gösteriliyor.")
    return names


def read_archive(path, key=DEFAULT, progress=None):
    self_test()
    with open(path, "rb") as stream:
        archive = Archive(stream, key, progress)
        table = archive.lookup("gachaitemset.txt")
        if not table:
            raise BadArchive("gachaitemset.txt bulunamadı.")
        report = Report(source=table.path, version=archive.version, path=str(path))
        archive.progress("Magic Pop ödülleri okunuyor…")
        for line in archive.lines(table):
            try:
                report.rows.append(parse_reward(line))
            except (ValueError, IndexError):
                report.skipped += 1
        if report.rows:
            items = item_table(archive, {row.item_id for row in report.rows}, report)
            names = name_table(archive, items, report)
            for row in report.rows:
                row.resolve(items, names)
        else:
            report.warn("Geçerli Magic Pop ödülü bulunamadı.")
        report.blocks = len(archive.seen)
        return report


EMPTY = "bu tabloda yok"
CATEGORIES = ("S Devil", "S Angel", "Gold Dragon Flag 2/2", "Gold Dragon Flag 5/5",
              "Luck taşı", "Steady taşı")
SEALS = ("Star", "Moon", "Sun", "Nova")
SERIES = SEALS + CATEGORIES[-2:]


def range_text(rows):
    """Her set ayrı kalır. Aktif olmayan satırlar aralığı değiştirmez."""
    if not rows:
        return EMPTY
    parts = []
    for group in (1, 2):
        subset = [r for r in rows if r.group == group and r.active]
        if not subset:
            continue
        rates = [r.rate for r in subset]
        lo, hi = min(rates), max(rates)
        text = percentage(lo)
        if lo != hi:
            text += " – " + percentage(hi)
        if any(r.uncertain for r in subset):
            text += " *"
        parts.append(("Kayıp " if group == 2 else "") + text)
    return " / ".join(parts) or "yalnız pasif"


def overview(report):
    special = {key: [] for key in CATEGORIES}
    by_degree = defaultdict(lambda: defaultdict(list))
    for row in report.rows:
        if row.category:
            special.setdefault(row.category, []).append(row)
        kind = row.seal or row.category
        if kind in SERIES:
            by_degree[row.degree][kind].append(row)
    incomplete = bool(report.rows) and any(not r.code for r in report.rows)

    def describe(rows):
        return MISSING if not rows and incomplete else range_text(rows)

    cards = [(k, describe(v)) for k, v in special.items()]
    degrees = sorted(by_degree, key=lambda x: (x is None, x or 0))
    matrix = [(f"{dg}. derece" if dg is not None else MISSING,
               *(describe(by_degree[dg][kind]) for kind in SERIES)) for dg in degrees]
    return cards, matrix


def excel_text(value):
    # Sunucu ve arşiv metni Excel formülü olarak çalışmamalı.
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


def csv_export(path, report, server=""):
    target = Path(path)
    if target.suffix.lower() != ".csv" or ":" in target.name:
        raise ValueError("Yalnız .csv uzantılı bir ad seçin.")
    if report.path and target.resolve() == Path(report.path).resolve():
        raise ValueError("Kaynak dosyasına yazılamaz.")
    # Yeni dosya oluşturur. Eski bir CSV veya bir sabit bağlantı bile açılamaz.
    with target.open("x", encoding="utf-8-sig", newline="") as out:
        writer = csv.writer(out, delimiter=";")
        writer.writerow([WARNING])
        writer.writerow(["Sunucu", "Set", "Gacha ID", "Eşya ID", "Ad", "Kod", "Etiket",
                         "Derece", "Mühür", "İstenen seviye", "Oran / 10000", "Oran %",
                         "Ortalama kart", "%50 için kart", "Adet", "Mavi özellik",
                         "Ham özellik", "Aktif", "Uyarı", "Ek 15", "Ek 16", "Ek 17", "Ek 18", "Ek 19"])
        for r in report.rows:
            avg = threshold = ""
            if r.group == 1:
                avg = decimal(average(r.rate), 6) if r.rate else "çıkmaz"
                threshold = cards50(r.rate) if r.rate else "çıkmaz"
            values = [server, "Kazanma" if r.group == 1 else "Kaybetme", r.gacha_id,
                      r.item_id, r.name, r.code or MISSING, r.category, r.degree, r.seal,
                      r.level, r.rate, decimal(r.rate/100) if r.rate else "çıkmaz", avg, threshold,
                      r.quantity, r.blue, r.raw_blue, "Evet" if r.active else "Hayır",
                      r.notice, *(r.extra or [""] * 5)]
            writer.writerow([excel_text(v) for v in values])
        writer.writerow([])
        writer.writerow([report.loss_text()])
        writer.writerow([NOTE])
        writer.writerow(["Atlanan satır", report.skipped])
        for warning in report.warnings:
            writer.writerow([excel_text(warning)])


# Ana tabloda önce olasılık ve kart bilgisi, ardından doğrulama alanları.
COLUMNS = {
    "label": ("Ad", 198, "w"), "degree": ("Derece", 68, "center"),
    "seal": ("Mühür", 74, "center"), "rate": ("Oran %", 82, "e"),
    "avg": ("Ort. kart", 91, "e"), "half": ("%50 için kart", 112, "e"),
    "quantity": ("Adet", 56, "center"), "blue": ("Mavi özellik", 157, "w"),
    "active": ("Aktif", 62, "center"), "code": ("Kod", 230, "w"),
    "item_id": ("Eşya ID", 79, "e"), "gacha_id": ("Gacha ID", 85, "e"),
    "level": ("Seviye", 72, "e"), "notice": ("Uyarı", 170, "w"),
    "extras": ("Ek sütunlar 15–19", 280, "w"),
}


def cell(r, col):
    if col == "rate":
        return percentage(r.rate) + (" *" if r.uncertain else "")
    if col == "avg":
        return decimal(average(r.rate), 4) if r.rate else "çıkmaz"
    if col == "half":
        return cards50(r.rate) if r.rate else "çıkmaz"
    if col == "active":
        return "Evet" if r.active else "Hayır"
    value = getattr(r, col)
    if value == "" and col == "code":
        return MISSING
    return "—" if value in ("", None) else value


def sort_key(r, col):
    if col == "avg":
        value = average(r.rate)
    elif col == "half":
        value = cards50(r.rate)
    else:
        value = getattr(r, col)
    if isinstance(value, str):
        return plain(value)
    return math.inf if value is None else value


def filtered(rows, query, degree):
    terms = plain(query).split()
    return [r for r in rows if (degree == "Tümü" or str(r.degree) == degree
                                or (r.degree is None and degree == "Belirsiz"))
            and all(term in r.search for term in terms)]


NAVY = "#10263c"
INK = "#182f45"
SLATE = "#50667b"
TEAL = "#006e66"
PALE = "#def3ec"
BG = "#f1f5f8"
WHITE = "#ffffff"
LINE = "#d7e0e7"
AMBER = "#885019"
WARN_BG = "#fff3d9"


class App:
    def __init__(self, root):
        self.root = root
        root.title(TITLE)
        root.configure(bg=BG)
        self.scale = min(1.6, max(1, root.winfo_fpixels("1i")/96))
        self.events = queue.Queue()
        self.report = None
        self.busy = False
        self.after_id = None
        self.group_rows = {1: [], 2: []}
        self.orders = {1: (None, False), 2: (None, False)}
        self.tables = {}
        self.shown = {}
        self.generation = 0
        self.server = tk.StringVar()
        self.query = tk.StringVar()
        self.degree = tk.StringVar(value="Tümü")
        self.status = tk.StringVar(value="Başlamak için yerel Media.pk2 dosyanızı seçin.")
        self.count = tk.StringVar(value="")
        self.detail = tk.StringVar(value="")
        self.configure_style()
        sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
        width = min(self.px(1370), sw - self.px(42))
        height = min(self.px(860), sh - self.px(90))
        root.geometry(f"{width}x{height}+{max(0,(sw-width)//2)}+{max(0,(sh-height)//2-24)}")
        root.minsize(min(width, self.px(890)), min(height, self.px(605)))
        self.make_header()
        self.make_footer()
        self.body = tk.Frame(root, bg=BG)
        self.body.pack(fill="both", expand=True, padx=self.px(18), pady=self.px(10))
        self.make_tabs()
        self.make_overview()
        self.make_tables()
        self.tab_changed()
        root.bind("<Control-o>", lambda _: self.pick())
        root.bind("<Control-f>", lambda _: self.focus_search())
        root.bind("<Control-s>", lambda _: self.save())
        root.after(60, self.poll)

    def px(self, n):
        return round(n*self.scale)

    def font(self, size=13, bold=False):
        return ("Segoe UI", -self.px(size), "bold" if bold else "normal")

    def label(self, parent, text="", size=13, bold=False, fg=INK, **kw):
        return tk.Label(parent, text=text, font=self.font(size, bold), bg=parent.cget("bg"),
                        fg=fg, anchor="w", bd=0, **kw)

    def button(self, parent, text, command, primary=False):
        bg = TEAL if primary else WHITE
        return tk.Button(parent, text=text, command=command, font=self.font(13, True),
                         bg=bg, fg=WHITE if primary else INK, relief="flat", bd=0,
                         activebackground="#075851" if primary else PALE,
                         activeforeground=WHITE if primary else TEAL, cursor="hand2",
                         padx=self.px(16), pady=self.px(8), highlightthickness=0)

    def configure_style(self):
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure(".", font=self.font(), background=BG, foreground=INK)
        style.configure("Treeview", rowheight=self.px(29), font=self.font(13),
                        background=WHITE, fieldbackground=WHITE, foreground=INK,
                        borderwidth=0, relief="flat")
        style.configure("Summary.Treeview", rowheight=self.px(24))
        style.map("Treeview", background=[("selected", "#c8eae5")],
                  foreground=[("selected", "#073e3a")])
        style.configure("Treeview.Heading", font=self.font(12, True), background="#e5ecf2",
                        foreground=INK, padding=(self.px(4), self.px(8)), relief="flat",
                        borderwidth=0)
        style.map("Treeview.Heading", background=[("active", "#d5e3e9")])
        style.configure("TEntry", fieldbackground=WHITE, bordercolor=LINE, padding=self.px(7))
        style.configure("TCombobox", padding=self.px(6), arrowcolor=TEAL, bordercolor=LINE)
        style.map("TCombobox", fieldbackground=[("readonly", WHITE)])
        style.configure("TNotebook", tabmargins=0, borderwidth=0, background=BG)
        style.configure("TNotebook.Tab", font=self.font(14, True), foreground=SLATE,
                        padding=(self.px(18), self.px(9)), background=BG, borderwidth=0)
        style.map("TNotebook.Tab", background=[("selected", WHITE)], foreground=[("selected", TEAL)])
        style.configure("Horizontal.TProgressbar", background="#20b7a2", troughcolor=LINE,
                        borderwidth=0, thickness=self.px(3))

    def make_header(self):
        top = tk.Frame(self.root, bg=NAVY)
        top.pack(fill="x")
        p = self.px
        badge = tk.Canvas(top, width=p(38), height=p(38), bg=NAVY, highlightthickness=0)
        badge.pack(side="left", padx=(p(19), p(10)), pady=p(13))
        badge.create_oval(p(2), p(2), p(36), p(36), outline="#74dcce", width=p(2))
        badge.create_polygon(*[p(x) for x in (19,6,23,15,32,19,23,23,19,32,15,23,6,19,15,15)],
                             fill="#ffd77a", outline="")
        self.label(top, TITLE, 21, True, WHITE).pack(side="left")
        self.label(top, "●  Çevrimdışı    /    Salt okunur", 13, True, "#9be3d8").pack(
            side="right", padx=p(20))
        bar = tk.Frame(self.root, bg=WHITE)
        bar.pack(fill="x")
        bar.columnconfigure(3, weight=1)
        self.open_btn = self.button(bar, "Media.pk2 seç", self.pick, True)
        self.open_btn.grid(row=0, column=0, padx=(p(18), p(16)), pady=p(12))
        self.label(bar, "Sunucu adı", 13, True).grid(row=0, column=1, padx=(0,p(8)))
        ttk.Entry(bar, textvariable=self.server, width=17, font=self.font()).grid(row=0, column=2)
        self.status_label = self.label(bar, textvariable=self.status, fg=SLATE)
        self.status_label.grid(row=0, column=3, sticky="ew", padx=p(16))
        self.status_label.bind("<Configure>", lambda ev: ev.widget.configure(wraplength=max(10,ev.width-4)))
        self.save_btn = self.button(bar, "CSV kaydet", self.save)
        self.save_btn.configure(bg=PALE, fg=TEAL, state="disabled")
        self.save_btn.grid(row=0, column=4, padx=(0,p(18)))
        rail = tk.Frame(self.root, bg=LINE, height=p(3))
        rail.pack(fill="x")
        self.progress = ttk.Progressbar(rail, mode="determinate")
        self.progress.place(x=0, y=0, relwidth=1, relheight=1)

    def make_footer(self):
        foot = tk.Frame(self.root, bg=WARN_BG)
        foot.pack(side="bottom", fill="x")
        self.label(foot, WARNING, 13, True, AMBER, wraplength=self.px(840), justify="left").pack(
            side="left", padx=self.px(18), pady=self.px(10))
        info = tk.Frame(self.root, bg=BG)
        info.pack(side="bottom", fill="x", padx=self.px(18), pady=(0,self.px(8)))
        self.info_btn = self.button(info, "Okuma raporu", self.show_info)
        self.info_btn.configure(state="disabled", pady=self.px(3))
        self.info_btn.pack(side="right")
        self.label(info, NOTE, 12, fg=SLATE, wraplength=self.px(690), justify="left").pack(
            side="left", fill="x", expand=True)

    def make_tabs(self):
        self.tabs = ttk.Notebook(self.body)
        self.tabs.pack(fill="both", expand=True)
        self.pages = []
        for title in ("Özet", "Kazanma", "Kaybetme"):
            page = tk.Frame(self.tabs, bg=WHITE)
            self.pages.append(page)
            self.tabs.add(page, text=title)
        self.tabs.bind("<<NotebookTabChanged>>", self.tab_changed)

    def make_tree(self, parent, columns, height):
        wrap = tk.Frame(parent, bg=WHITE)
        wrap.pack(fill="both", expand=True)
        wrap.rowconfigure(0, weight=1)
        wrap.columnconfigure(0, weight=1)
        tree = ttk.Treeview(wrap, columns=columns, show="headings", selectmode="browse", height=height)
        vert = ttk.Scrollbar(wrap, orient="vertical", command=tree.yview)
        horiz = ttk.Scrollbar(wrap, orient="horizontal", command=tree.xview)
        tree.configure(yscrollcommand=vert.set, xscrollcommand=horiz.set)
        tree.grid(row=0, column=0, sticky="nsew")
        vert.grid(row=0, column=1, sticky="ns")
        horiz.grid(row=1, column=0, sticky="ew")
        tree.tag_configure("odd", background="#f5f8fa")
        tree.tag_configure("off", foreground="#758392")
        tree.tag_configure("extra", background=WARN_BG, foreground=AMBER)
        return tree

    def make_overview(self):
        p = self.px
        page = self.pages[0]
        top = tk.Frame(page, bg=WHITE)
        top.pack(fill="x", padx=p(14), pady=(p(14),p(6)))
        self.label(top, "Ödül özeti", 17, True).pack(side="left")
        self.totals = self.label(top, "", 13, True, TEAL)
        self.totals.pack(side="right")
        self.cards = tk.Frame(page, bg=WHITE)
        self.cards.pack(fill="x", padx=p(10), pady=p(4))
        self.description = self.label(page, "Dosya seçildiğinde ödüller ve derece aralıkları burada görünür.",
                                      13, fg=SLATE)
        self.description.pack(fill="x", padx=p(14), pady=p(6))
        box = tk.Frame(page, bg=WHITE)
        box.pack(fill="both", expand=True, padx=p(14), pady=(0,p(8)))
        headers = ("Derece", *SERIES)
        self.matrix = self.make_tree(box, headers, 6)
        self.matrix.configure(style="Summary.Treeview")
        for col in headers:
            self.matrix.heading(col, text=col)
            self.matrix.column(col, width=p(118), minwidth=p(110), stretch=True, anchor="center")
        self.matrix.bind("<Double-1>", self.open_degree)
        self.matrix.bind("<Return>", self.open_degree)
        self.draw_cards([(key, "—") for key in CATEGORIES])

    def draw_cards(self, cards):
        for child in self.cards.winfo_children():
            child.destroy()
        per_line = 6 if len(cards) <= 6 else 4
        for i in range(6):
            self.cards.columnconfigure(i, weight=1 if i<per_line else 0, uniform="card" if i<per_line else "")
        for i, (name, rate) in enumerate(cards):
            block = tk.Frame(self.cards, bg="#f0f6f7", highlightbackground="#dcebee", highlightthickness=1)
            block.grid(row=i//per_line, column=i%per_line, padx=self.px(4), pady=self.px(3), sticky="nsew")
            self.label(block, name, 12, True, SLATE, wraplength=self.px(155), justify="left").pack(
                fill="x", padx=self.px(10), pady=(self.px(9),0))
            no_data = rate in ("—", EMPTY, MISSING, "yalnız pasif")
            self.label(block, rate, 13 if no_data else 16, True, SLATE if no_data else TEAL,
                       wraplength=self.px(155), justify="left").pack(
                fill="x", padx=self.px(10), pady=(self.px(2), self.px(9)))


    def make_tables(self):
        p = self.px
        self.combos = []
        self.search_boxes = {}
        for group in (1, 2):
            page = self.pages[group]
            bar = tk.Frame(page, bg=WHITE)
            bar.pack(fill="x", padx=p(14), pady=p(12))
            self.label(bar, "Ara", 13, True).pack(side="left")
            search = ttk.Entry(bar, textvariable=self.query, font=self.font(), width=23)
            search.pack(side="left", padx=(p(8),p(14)))
            self.search_boxes[group] = search
            self.label(bar, "Derece", 13, True).pack(side="left")
            combo = ttk.Combobox(bar, textvariable=self.degree, values=("Tümü",), width=9,
                                 state="readonly", font=self.font())
            combo.pack(side="left", padx=p(8))
            self.combos.append(combo)
            self.button(bar, "Temizle", self.clear_filter).pack(side="left")
            self.label(bar, textvariable=self.count, fg=SLATE).pack(side="right")
            if group == 2:
                self.loss_label = self.label(page, "", 13, True, TEAL)
                self.loss_label.pack(fill="x", padx=p(14), pady=(0,p(9)))
            details = tk.Frame(page, bg="#eaf3f5")
            details.pack(side="bottom", fill="x", padx=p(14), pady=(p(6),p(10)))
            self.label(details, textvariable=self.detail, fg=INK, size=12,
                       justify="left", wraplength=p(810)).pack(side="left", padx=p(10), pady=p(7))
            box = tk.Frame(page, bg=WHITE)
            box.pack(fill="both", expand=True, padx=p(14))
            columns = [c for c in COLUMNS if group == 1 or c not in ("avg", "half")]
            tree = self.make_tree(box, columns, 6)
            self.tables[group] = tree
            for col in columns:
                label, size, align = COLUMNS[col]
                tree.heading(col, text=label, command=lambda c=col, g=group: self.sort(g,c))
                tree.column(col, width=p(size), minwidth=p(40), stretch=col in ("label", "code"),
                            anchor=align)
            tree.bind("<<TreeviewSelect>>", lambda _, g=group: self.show_row(g))
            tree.bind("<Double-1>", lambda _, g=group: self.show_row(g, True))
            tree.bind("<Return>", lambda _, g=group: self.show_row(g, True))
        self.query.trace_add("write", self.schedule)
        self.degree.trace_add("write", self.schedule)

    def focus_search(self):
        group = self.tabs.index("current") or 1
        self.tabs.select(group)
        self.search_boxes[group].focus_set()
        self.search_boxes[group].selection_range(0, "end")

    def open_degree(self, event):
        selection = self.matrix.selection()
        if not selection:
            return
        text = self.matrix.set(selection[0], "Derece")
        self.query.set("")
        self.degree.set(text.split(".")[0] if text != MISSING else "Belirsiz")
        self.tabs.select(1)

    def clear_filter(self):
        self.query.set("")
        self.degree.set("Tümü")

    def tab_changed(self, *_):
        self.schedule()

    def schedule(self, *_):
        self.generation += 1
        if self.after_id is not None:
            self.root.after_cancel(self.after_id)
        self.after_id = self.root.after(110, self.render_table)

    def sort(self, group, col):
        old, descending = self.orders[group]
        self.orders[group] = (col, not descending if old == col else False)
        self.schedule()

    def render_table(self):
        self.after_id = None
        group = self.tabs.index("current")
        if group == 0:
            return
        current = self.generation
        tree = self.tables[group]
        children = tree.get_children()
        if children:
            tree.delete(*children)
        rows = filtered(self.group_rows[group], self.query.get(), self.degree.get())
        column, reverse = self.orders[group]
        if column:
            rows.sort(key=lambda r: sort_key(r, column), reverse=reverse)
        cols = tree["columns"]
        has_extras = any(r.extra for r in self.group_rows[group])
        if has_extras:
            cols = [c for c in cols if c not in ("notice", "extras")]
            cols[4:4] = ["notice", "extras"]
        else:
            cols = [c for c in cols if c not in ("notice", "extras")]
        tree.configure(displaycolumns=cols)
        for col in cols:
            suffix = ("  ▼" if reverse else "  ▲") if column == col else ""
            tree.heading(col, text=COLUMNS[col][0]+suffix)
        self.shown[group] = rows
        self.count.set(f"{len(rows)} / {len(self.group_rows[group])} satır")
        self.detail.set("Satır seçerek ayrıntıları görün.  •  Sıralamak için sütun adına tıklayın."
                        if rows else "Eşleşen ödül bulunamadı.")
        if group == 2 and self.report:
            visible = sum(r.rate for r in rows if r.active)
            note = "" if len(rows) == len(self.group_rows[group]) else f"     Filtrede  %{decimal(visible/100)}"
            self.loss_label.configure(text=self.report.loss_text()+note,
                                      fg=TEAL if self.report.loss_total == LIMIT else AMBER)
        # Tk yalnızca ana iş parçacığından ve kısa gruplar halinde güncellenir.
        all_cols = tree["columns"]

        def insert_batch(start):
            if current != self.generation:
                return
            end = min(start+120, len(rows))
            for i in range(start, end):
                r = rows[i]
                tags = ("extra",) if r.uncertain else ("off",) if not r.active else ("odd",) if i%2 else ()
                tree.insert("", "end", iid=str(i), values=[cell(r,c) for c in all_cols], tags=tags)
            if end < len(rows):
                self.root.after(1, insert_batch, end)
        insert_batch(0)

    def show_row(self, group, popup=False):
        sel = self.tables[group].selection()
        if not sel or group != self.tabs.index("current"):
            return
        rows = self.shown.get(group, [])
        if int(sel[0]) >= len(rows):
            return
        r = rows[int(sel[0])]
        fields = [f"{r.code or MISSING}    •    Eşya ID {r.item_id}    •    Gacha ID {r.gacha_id}",
                  f"Ad  {r.name}    •    Ham oran  {r.rate} / 10000    •    Seviye  {cell(r,'level')}"]
        if r.extra:
            fields.append("   ".join(s for s in (r.notice, r.extras) if s))
        self.detail.set("\n".join(fields)[:360])
        if popup:
            fields.extend((f"Adet  {r.quantity}    •    Aktif  {cell(r,'active')}",
                           f"Mavi özellik  {cell(r,'blue')}", f"Ham değer  {r.raw_blue or '—'}"))
            messagebox.showinfo("Ödül ayrıntısı", "\n\n".join(fields), parent=self.root)

    def pick(self):
        if self.busy:
            return
        path = filedialog.askopenfilename(parent=self.root, title="Media.pk2 seç",
                                          filetypes=[("PK2 arşivi", "*.pk2"), ("Tüm dosyalar", "*.*")])
        if path:
            self.start(path)

    def start(self, path, key=DEFAULT):
        if self.busy:
            return
        self.busy = True
        self.report = None
        self.generation += 1
        self.clear_filter()
        self.tabs.select(0)
        self.draw_cards([(k, "—") for k in CATEGORIES])
        self.description.configure(text="Ödüller ve adlar eşleştiriliyor…")
        self.totals.configure(text="")
        self.loss_label.configure(text="")
        self.detail.set("")
        self.count.set("")
        self.shown.clear()
        for g, tree in self.tables.items():
            self.tabs.tab(g, text="Kazanma" if g == 1 else "Kaybetme")
            self.group_rows[g] = []
            self.orders[g] = (None, False)
            tree.delete(*tree.get_children())
        self.matrix.delete(*self.matrix.get_children())
        self.status_label.configure(fg=SLATE)
        self.status.set("Dosya açılıyor…")
        for button in self.open_btn, self.info_btn, self.save_btn:
            button.configure(state="disabled")
        self.progress.configure(mode="indeterminate")
        self.progress.start(12)

        def worker():
            try:
                report = read_archive(path, key, lambda s: self.events.put(("status", s)))
            except KeyMismatch as exc:
                self.events.put(("key", (path, str(exc))))
            except (OSError, ValueError) as exc:
                self.events.put(("error", str(exc) if isinstance(exc, ValueError) else
                                 "Dosya okunamadı. Konumu ve okuma iznini kontrol edin."))
            except Exception as exc:
                self.events.put(("error", f"Dosya okunamadı ({type(exc).__name__})."))
            else:
                self.events.put(("done", report))
        threading.Thread(target=worker, name="PK2-reader", daemon=True).start()

    def poll(self):
        try:
            while True:
                event, payload = self.events.get_nowait()
                if event == "status":
                    self.status.set(payload)
                    continue
                self.busy = False
                self.progress.stop()
                self.progress.configure(mode="determinate", value=100 if event == "done" else 0)
                self.open_btn.configure(state="normal")
                if event == "done":
                    self.present(payload)
                elif event == "key":
                    path, reason = payload
                    self.status.set(reason)
                    key = simpledialog.askstring("Arşiv anahtarı", reason + "\nBu arşivin anahtarını girin.",
                                                 parent=self.root, show="*")
                    if key:
                        self.start(path, key)
                    else:
                        self.description.configure(text="Anahtar girilmedi. Okuma iptal edildi.")
                else:
                    self.status.set(payload)
                    self.status_label.configure(fg=AMBER)
                    self.description.configure(text="Ödüller bulunamadı.")
                    messagebox.showerror(TITLE, payload, parent=self.root)
        except queue.Empty:
            pass
        finally:
            self.root.after(60, self.poll)

    def present(self, report):
        self.report = report
        for group in (1,2):
            self.group_rows[group] = [r for r in report.rows if r.group == group]
            title = "Kazanma" if group == 1 else "Kaybetme"
            self.tabs.tab(group, text=f"{title}   {len(self.group_rows[group])}")
        nums = sorted({r.degree for r in report.rows if r.degree is not None})
        options = ["Tümü", *map(str,nums)]
        if any(r.degree is None for r in report.rows):
            options.append("Belirsiz")
        for combo in self.combos:
            combo.configure(values=options)
        cards, matrix = overview(report)
        self.draw_cards(cards)
        for i, line in enumerate(matrix):
            self.matrix.insert("", "end", values=line, tags=("odd",) if i%2 else ())
        self.totals.configure(text=report.loss_text(), fg=TEAL if report.loss_total == LIMIT else AMBER)
        unknown = sum(r.uncertain for r in report.rows)
        desc = "Aktif oranlar  •  En düşük – en yüksek  •  Dereceye çift tıklayarak tabloya geçin."
        if not matrix:
            desc = "Dereceye göre ödül bilgisi bulunamadı."
        if unknown:
            desc += f"      * {unknown} satırda ek oran var, kesin değil."
        self.description.configure(text=desc, fg=AMBER if unknown else SLATE, wraplength=self.px(810), justify="left")
        self.info_btn.configure(state="normal")
        self.save_btn.configure(state="normal" if report.rows else "disabled")
        info = f"{len(report.rows)} satır okundu    •    {report.skipped} satır atlandı"
        if report.warnings:
            info += "\n" + report.warnings[0]
        self.status.set(info)
        self.status_label.configure(fg=AMBER if report.warnings or report.skipped else TEAL)
        self.schedule()

    def show_info(self):
        report = self.report
        if not report:
            return
        lines = [report.path, report.source, f"PK2 sürümü  0x{report.version:08X}",
                 f"Okunan dizin bloğu  {report.blocks}", f"Atlanan satır  {report.skipped}",
                 f"Pasif ödül  {sum(not r.active for r in report.rows)}", report.loss_text(),
                 "Özet ve toplamlar aktif satırları kullanır. Kayıp etiketi set 2’yi belirtir.",
                 "Ek sütunların anlamı bilinmiyor. Oranlar yalnız 3. sütundan hesaplanır.",
                 "CSV her iki setteki tüm satırları içerir.", *report.warnings[:12]]
        messagebox.showinfo("Okuma raporu", "\n".join(lines), parent=self.root)

    def save(self):
        if not self.report or not self.report.rows or self.busy:
            return
        path = filedialog.asksaveasfilename(parent=self.root, title="Tüm ödülleri yeni CSV’ye kaydet",
                                            filetypes=[("CSV", "*.csv")], defaultextension=".csv",
                                            initialfile="MagicPop_Oranlari.csv", confirmoverwrite=False)
        if not path:
            return
        try:
            csv_export(path, self.report, self.server.get().strip())
        except FileExistsError:
            messagebox.showerror(TITLE, "Bu dosya zaten var. Yeni bir ad seçin.", parent=self.root)
        except (OSError, ValueError) as exc:
            messagebox.showerror(TITLE, str(exc) if isinstance(exc, ValueError) else
                                 "CSV kaydedilemedi. Klasörü kontrol edin.", parent=self.root)
        else:
            self.status.set(f"CSV kaydedildi  •  {Path(path).name}  •  {self.report.skipped} satır atlandı")


def main():
    if "--self-test" in sys.argv:
        result = self_test()
        if sys.stdout:
            print(result)
        # İsteğe bağlı yerel arşivle, pencere açmadan paket ve Tk uyumunu da dene.
        if len(sys.argv) == 3:
            report = read_archive(sys.argv[2])
            if not report.rows:
                raise ValueError("Geçerli Magic Pop ödülü bulunamadı.")
            root = tk.Tk()
            root.withdraw()
            try:
                app = App(root)
                app.present(report)
                root.update_idletasks()
                if sys.stdout:
                    print(len(report.rows), report.loss_text())
            finally:
                root.destroy()
        return
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.user32.SetProcessDPIAware()
    root = tk.Tk()
    root.withdraw()
    try:
        self_test()
    except ValueError as exc:
        messagebox.showerror(TITLE, str(exc), parent=root)
        root.destroy()
        return
    app = App(root)
    root.deiconify()
    if len(sys.argv) == 2 and sys.argv[1].lower().endswith(".pk2"):
        root.after(120, app.start, sys.argv[1])
    root.mainloop()


if __name__ == "__main__":
    main()
