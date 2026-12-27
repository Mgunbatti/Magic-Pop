"""Data models, probability math, and formatting helpers for Magic Pop Oran Okuyucu."""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

TITLE = "Magic Pop Oran Okuyucu"
VERSION = "2.0"
WARNING = (
    "Bu oranlar istemci dosyasından okundu. Zar sunucuda atılır, "
    "sunucu farklı oran kullanıyor olabilir."
)
NOTE = (
    "Derece, tür ve mühür bilgileri itemdata / eşya kodundan çıkarılır. "
    "Kart tahminleri sabit, bağımsız çekiliş varsayar."
)
MISSING = "bulunamadı"
LIMIT = 10000
EMPTY = "bu tabloda yok"

CATEGORIES = (
    "S Devil",
    "S Angel",
    "Gold Dragon Flag 2/2",
    "Gold Dragon Flag 5/5",
    "Luck taşı",
    "Steady taşı",
)
SEALS = ("Star", "Moon", "Sun", "Nova")
SERIES = SEALS + ("Luck taşı", "Steady taşı")

WEAPON_SUBTYPES = {
    2: "Kılıç",
    3: "Bıçak",
    4: "Mızrak",
    5: "Glaive",
    6: "Yay",
    7: "Tek El Kılıç",
    8: "Çift El Kılıç",
    9: "Balta",
    10: "Warlock Rod",
    11: "Staff",
    12: "Arbalet",
    13: "Hançer",
    14: "Harp",
    15: "Cleric Rod",
}
ACCESSORY_SUBTYPES = {1: "Küpe", 2: "Kolye", 3: "Yüzük"}


def average(rate: int, scale: int = LIMIT) -> float | None:
    return scale / rate if rate and scale > 0 else None


def cards_for_probability(rate: int, target_prob: float, scale: int = LIMIT) -> int | None:
    if not rate or rate <= 0 or scale <= 0:
        return None
    if rate >= scale:
        return 1
    if not 0.0 < target_prob < 1.0:
        raise ValueError("Hedef olasılık 0 ile 1 arasında olmalı.")
    return math.ceil(math.log(1.0 - target_prob) / math.log1p(-rate / scale))


def cards50(rate: int, scale: int = LIMIT) -> int | None:
    return cards_for_probability(rate, 0.5, scale)


def cards90(rate: int, scale: int = LIMIT) -> int | None:
    return cards_for_probability(rate, 0.9, scale)


def prob_after_cards(rate: int, cards: int, scale: int = LIMIT) -> float:
    if rate <= 0 or cards <= 0 or scale <= 0:
        return 0.0
    if rate >= scale:
        return 1.0
    return 1.0 - math.exp(cards * math.log1p(-rate / scale))


def decimal(value: float, digits: int = 2) -> str:
    return f"{value:.{digits}f}".rstrip("0").rstrip(".").replace(".", ",")


def percentage(rate: int, scale: int = LIMIT) -> str:
    if not rate:
        return "çıkmaz"
    digits = 2 if scale <= 10000 else 4
    return "%" + decimal(rate * 100 / scale, digits)


def plain(text: str) -> str:
    return text.casefold().replace("i\u0307", "i").replace("ı", "i")


def parse_blue(raw: str) -> tuple[str, dict[str, int]]:
    if raw.lower() in ("", "xxx", "0"):
        return "", {}
    labels: list[str] = []
    stats: dict[str, int] = {}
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


@dataclass(slots=True)
class ItemMeta:
    item_id: int
    code: str
    name_key: str = ""
    desc_key: str = ""
    level: int | None = None
    country: int | None = None
    type_id: tuple[int, int, int, int] | None = None
    rarity: int | None = None
    item_class: int | None = None
    source_file: str = ""
    from_unlisted: bool = False


@dataclass(slots=True)
class GachaTreeNode:
    active: bool
    type_id: tuple[int, int, int, int]
    root_id: int
    root_key: str
    sub_id: int
    sub_key: str
    max_degree: int = 0


@dataclass(slots=True)
class SkippedRow:
    line_no: int
    file_name: str
    reason: str
    preview: str


@dataclass(slots=True)
class ArchiveDiagnostics:
    pk2_version: int = 0
    key_mode: str = ""
    gacha_files: list[str] = field(default_factory=list)
    itemdata_listed: int = 0
    itemdata_read: int = 0
    itemdata_unlisted_recovered: int = 0
    itemdata_encrypted: list[str] = field(default_factory=list)
    textdata_read: int = 0
    has_gacha_tree: bool = False
    tree_entries: int = 0
    npc_map_rows: list[str] = field(default_factory=list)
    rate_scale: int = LIMIT
    sets_found: list[int] = field(default_factory=list)
    skipped_samples: list[SkippedRow] = field(default_factory=list)


def classify_full(
    code: str, stats: dict[str, int], meta: ItemMeta | None = None
) -> tuple[int | None, str, str, str, str, str]:
    """Return (degree, seal, category, item_type, sub_type, race)."""
    c = (code or "").upper()
    type_id = meta.type_id if meta else None
    country = meta.country if meta else None
    rarity = meta.rarity if meta else None
    item_class = meta.item_class if meta else None

    # 1. Race
    if country == 0 or "_CH_" in c:
        race = "Çin"
    elif country == 1 or "_EU_" in c:
        race = "Avrupa"
    else:
        race = "Ortak"

    # 2. Item type & sub-type from TypeID1..4 (authoritative) or CodeName fallback
    item_type = ""
    sub_type = ""
    if type_id and type_id[0] == 3:
        t2, t3, t4 = type_id[1], type_id[2], type_id[3]
        if t2 == 1:
            if t3 == 6:
                item_type = "Silah"
                sub_type = WEAPON_SUBTYPES.get(t4, "")
            elif t3 == 4:
                item_type = "Kalkan"
            elif t3 in (1, 2, 3, 9, 10, 11):
                item_type = "Zırh"
                sub_type = (
                    "Kumaş" if t3 in (1, 9) else "Hafif" if t3 in (2, 10) else "Ağır"
                )
            elif t3 in (5, 12):
                item_type = "Takı"
                sub_type = ACCESSORY_SUBTYPES.get(t4, "")
            elif t3 == 13 and t4 in (1, 2, 3):
                item_type = "Avatar"
                sub_type = {1: "Şapka", 2: "Kıyafet", 3: "Aksesuar"}.get(t4, "")
            elif t3 == 13 and t4 == 4:
                item_type = "Bayrak / Nişan"
            elif t3 == 14 and t4 == 1:
                item_type = "Devil / Angel"
        elif t2 == 2 and t3 == 1:
            item_type = "Pet"
        elif t2 == 3:
            if t3 == 10 and t4 == 4:
                item_type = "Adv Elixir"
            elif t3 == 11 and t4 == 7:
                item_type = "Simya Taşı"
            elif t3 == 11 and t4 == 17:
                item_type = "Şans Tozu"
            elif t3 == 13:
                item_type = "Scroll / Özel"
            else:
                item_type = "Etkinlik / Diğer"

    if not item_type and c:
        if "NASRUN" in c or "AMALRUN" in c:
            item_type = "Devil / Angel"
        elif "GOLDDRAGONFLAG" in c or "GACHA_ROC" in c or re.search(r"_ROC_[MWF]$", c):
            item_type = "Bayrak / Nişan"
        elif "_AVATAR_" in c:
            item_type = "Avatar"
        elif "UPPER_REINFORCE_RECIPE" in c:
            item_type = "Adv Elixir"
        elif "MAGICSTONE" in c or ("STONE" in c and re.search(r"_(?:LUCK|LUCKY|STEADY|SOLID|ASTRAL|IMMORTAL)", c)):
            item_type = "Simya Taşı"
        elif re.search(r"_(?:SWORD|BLADE|SPEAR|TBLADE|BOW|TSWORD|AXE|DARKSTAFF|TSTAFF|CROSSBOW|DAGGER|HARP|STAFF)_", c):
            item_type = "Silah"
        elif "_SHIELD_" in c:
            item_type = "Kalkan"
        elif re.search(r"_(?:HEAVY|LIGHT|CLOTHES|ROBE|ARMOR)_", c):
            item_type = "Zırh"
        elif re.search(r"_(?:RING|EARRING|NECKLACE)_", c):
            item_type = "Takı"
        elif "PET" in c or "COS_" in c:
            item_type = "Pet"
        elif "SCROLL" in c:
            item_type = "Scroll / Özel"
        else:
            item_type = "Etkinlik / Diğer"

    # 3. Degree — ONLY for degree-bearing item types (never Summon Flower / Avatar / Flag!)
    degree: int | None = None
    if item_type in ("Silah", "Kalkan", "Zırh", "Takı"):
        if item_class is not None and 1 <= item_class <= 60:
            degree = ((item_class - 1) // 3) + 1
        else:
            m = re.search(r"(?:^|_)(\d{2})(?:_[A-Z]{2})?(?:_[ABC]_RARE)?$", c)
            if not m:
                m = re.search(r"_(\d{2})(?:_|$)", c)
            degree = int(m[1]) if m else None
    elif item_type in ("Simya Taşı", "Adv Elixir"):
        if item_class is not None and 1 <= item_class <= 20:
            degree = item_class
        else:
            m = re.search(r"_(\d{1,2})$", c)
            if not m:
                m = re.search(r"_(\d{2})(?:_|$)", c)
            degree = int(m[1]) if m else None

    # 4. Seal
    seal = ""
    for suffix, label in (("_A_RARE", "Star"), ("_B_RARE", "Moon"), ("_C_RARE", "Sun")):
        if c.endswith(suffix):
            seal = "Nova" if label == "Star" and degree is not None and degree >= 11 else label
            break
    if not seal and item_type in ("Silah", "Kalkan", "Zırh", "Takı") and rarity == 2:
        seal = "SOX"

    # 5. Special category (for overview cards & quick filtering)
    category = ""
    if "NASRUN_UNIQUE" in c:
        category = "S Devil"
    elif "NASRUN" in c and item_type == "Devil / Angel":
        category = "Devil Spirit"
    elif "AMALRUN_UNIQUE" in c:
        category = "S Angel"
    elif "AMALRUN" in c and item_type == "Devil / Angel":
        category = "Angel Spirit"
    elif "GOLDDRAGONFLAG" in c:
        category = "Gold Dragon Flag"
        if "STR" in stats and "INT" in stats:
            category += f" {stats['STR']}/{stats['INT']}"
    elif item_type == "Bayrak / Nişan" and "ROC" in c:
        category = "Roc Nişanı"
        if "STR" in stats and "INT" in stats:
            category += f" {stats['STR']}/{stats['INT']}"
    elif item_type == "Adv Elixir":
        category = "Adv Elixir"
    elif item_type == "Avatar":
        category = "Avatar"
    elif item_type == "Pet":
        category = "Pet"
    elif "STONE" in c and re.search(r"_(?:LUCK|LUCKY)(?:_|$)", c):
        category = "Luck taşı"
    elif "STONE" in c and re.search(r"_(?:STEADY|SOLID)(?:_|$)", c):
        category = "Steady taşı"
    elif "STONE" in c and re.search(r"_ASTRAL(?:_|$)", c):
        category = "Astral taşı"
    elif "STONE" in c and re.search(r"_IMMORTAL(?:_|$)", c):
        category = "Immortal taşı"

    return degree, seal, category, item_type, sub_type, race


def classify(code: str, stats: dict[str, int], meta: ItemMeta | None = None) -> tuple[int | None, str, str]:
    """Backward-compatible 3-tuple classification helper."""
    degree, seal, category, _, _, _ = classify_full(code, stats, meta)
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
    rate_scale: int = LIMIT
    name: str = ""
    code: str = ""
    level: int | None = None
    degree: int | None = None
    seal: str = ""
    category: str = ""
    item_type: str = ""
    sub_type: str = ""
    race: str = ""
    blue: str = ""
    description: str = ""
    tree_visible: bool | None = None
    recovered_unlisted: bool = False
    search: str = ""

    @property
    def notice(self) -> str:
        parts = []
        if self.uncertain:
            parts.append("ek oran var, kesin değil")
        if self.recovered_unlisted:
            parts.append("listelenmemiş itemdata")
        if self.tree_visible is False and self.group == 1:
            parts.append("UI ağacında gizli")
        return " · ".join(parts)

    @property
    def extras(self) -> str:
        if not self.extra:
            return ""
        return "  ".join(f"{i}={v or '∅'}" for i, v in enumerate(self.extra, 15))

    @property
    def extra_rates_text(self) -> str:
        if not self.extra:
            return ""
        head = f"Kademe {self.extra[0]}" if self.extra[0] else ""
        rates = []
        for val in self.extra[1:]:
            if val.isdecimal():
                rates.append(percentage(int(val), self.rate_scale))
            else:
                rates.append(val or "∅")
        tail = " / ".join(rates)
        return f"{head} · {tail}".strip(" ·")

    def resolve(
        self,
        items: dict[int, ItemMeta | tuple],
        names: dict[str, str],
        tree_map: dict[tuple[int, int, int, int], list[GachaTreeNode]] | None = None,
    ) -> None:
        entry = items.get(self.item_id)
        meta: ItemMeta | None = None
        if isinstance(entry, ItemMeta):
            meta = entry
            self.code = entry.code
            key = entry.name_key
            self.level = entry.level
            self.recovered_unlisted = entry.from_unlisted
            if entry.desc_key:
                self.description = names.get(entry.desc_key, "")
        elif isinstance(entry, tuple):
            self.code, key, self.level = entry
        else:
            self.code, key, self.level = "", "", None

        self.name = names.get(key) or self.code or f"ID {self.item_id}"
        self.blue, stats = parse_blue(self.raw_blue)
        (
            self.degree,
            self.seal,
            self.category,
            self.item_type,
            self.sub_type,
            self.race,
        ) = classify_full(self.code, stats, meta)

        if tree_map is not None and self.group == 1:
            if meta and meta.type_id:
                nodes = [n for n in tree_map.get(meta.type_id, ()) if n.active]
                if not nodes:
                    self.tree_visible = False
                else:
                    self.tree_visible = any(
                        n.max_degree == 0 or self.degree is None or self.degree <= n.max_degree
                        for n in nodes
                    )
            else:
                self.tree_visible = None

        self.search = plain(
            " ".join(
                (
                    self.name,
                    self.code,
                    self.category,
                    self.item_type,
                    self.sub_type,
                    self.race,
                    self.seal,
                    self.blue,
                    self.notice,
                    str(self.item_id),
                    str(self.gacha_id),
                )
            )
        )

    @property
    def label(self) -> str:
        if self.category.startswith(("Gold Dragon Flag", "Roc Nişanı")):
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
    rate_scale: int = LIMIT
    language_mode: str = "auto"
    diagnostics: ArchiveDiagnostics = field(default_factory=ArchiveDiagnostics)
    tree_nodes: list[GachaTreeNode] = field(default_factory=list)

    def warn(self, message: str) -> None:
        if message not in self.warnings:
            self.warnings.append(message)

    def groups(self) -> list[int]:
        return sorted({r.group for r in self.rows})

    @property
    def loss_total(self) -> int:
        return sum(r.rate for r in self.rows if r.group == 2 and r.active)

    def loss_text(self) -> str:
        if not any(r.group == 2 for r in self.rows):
            return "Kaybetme ödülü bu tabloda yok."
        total = self.loss_total
        pct = decimal(total * 100 / self.rate_scale, 2 if self.rate_scale <= 10000 else 4)
        return (
            f"Kaybetme seti · Aktif toplam  %{pct}  ({total} / {self.rate_scale})"
            + (f"   •   Toplam {self.rate_scale} değil!" if total != self.rate_scale else "")
        )


@dataclass(slots=True)
class DiffRow:
    status: str  # "changed", "only_a", "only_b", "same"
    group: int
    code: str
    name: str
    blue: str
    degree: int | None
    seal: str
    item_type: str
    rate_a: int | None
    rate_b: int | None
    scale_a: int = LIMIT
    scale_b: int = LIMIT
    active_a: bool | None = None
    active_b: bool | None = None
    qty_a: int | None = None
    qty_b: int | None = None

    @property
    def rate_a_text(self) -> str:
        if self.rate_a is None:
            return "—"
        return percentage(self.rate_a, self.scale_a)

    @property
    def rate_b_text(self) -> str:
        if self.rate_b is None:
            return "—"
        return percentage(self.rate_b, self.scale_b)

    @property
    def delta_text(self) -> str:
        if self.rate_a is None:
            return "Sadece B"
        if self.rate_b is None:
            return "Sadece A"
        pa = self.rate_a * 100 / self.scale_a
        pb = self.rate_b * 100 / self.scale_b
        diff = pb - pa
        if abs(diff) < 1e-9:
            return "Aynı"
        sign = "+" if diff > 0 else ""
        ratio = f" (×{decimal(pb / pa, 2)})" if pa > 0 and pb > 0 else ""
        return f"{sign}%{decimal(diff, 3)}{ratio}"


@dataclass(slots=True)
class DiffReport:
    path_a: str
    path_b: str
    rows: list[DiffRow] = field(default_factory=list)
    only_a: int = 0
    only_b: int = 0
    changed: int = 0
    same: int = 0
