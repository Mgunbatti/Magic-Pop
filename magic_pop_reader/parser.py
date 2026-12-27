"""Universal Magic Pop parser, item/name resolvers, overview builder, and 2-PK2 diff engine."""
from __future__ import annotations

import re
from collections import defaultdict, deque

from .models import (
    CATEGORIES,
    EMPTY,
    LIMIT,
    MISSING,
    SERIES,
    ArchiveDiagnostics,
    DiffReport,
    DiffRow,
    GachaTreeNode,
    ItemMeta,
    Report,
    Reward,
    SkippedRow,
    percentage,
)
from .pk2 import Archive, BadArchive, DEFAULT, DEFAULT_BASE_KEY, Entry, self_test

LATIN = re.compile(r"[A-Za-zÀ-ÖØ-öø-ɏ]")
CJK = re.compile(r"[\uac00-\ud7a3\u4e00-\u9fff\u3040-\u30ff]")
HEADER_TOKENS = {"service", "set_id", "refitemid", "ratio", "gacha_id"}


def _is_header_row(fields: list[str]) -> bool:
    low = [f.strip().lower() for f in fields[:6]]
    return any(tok in HEADER_TOKENS for tok in low)


def _parse_int(val: str) -> int | None:
    s = val.strip()
    if not s or "\ufffd" in s or len(s) > 20:
        return None
    try:
        return int(s)
    except ValueError:
        return None


def parse_reward(line: str, rate_scale: int = LIMIT, allow_any_positive_rate: bool = False) -> Reward:
    """Parse a single gachaitemset.txt row."""
    fields = [part.strip() for part in line.split("\t")]
    if len(fields) < 6 or any("\ufffd" in s or len(s) > 20 for s in fields[:6]):
        raise ValueError("Sütun sayısı eksik veya bozuk.")
    service, group, ident, rate, qty, gacha = map(int, fields[:6])
    if service not in (0, 1):
        raise ValueError(f"Geçersiz service değeri: {service}")
    if group < 1:
        raise ValueError(f"Geçersiz set/grup değeri: {group}")
    if ident <= 0:
        raise ValueError(f"Geçersiz eşya ID: {ident}")
    if rate < 0 or (not allow_any_positive_rate and rate > rate_scale):
        raise ValueError(f"Oran aralık dışı ({rate} / {rate_scale})")
    if qty < 0 or gacha < 0:
        raise ValueError("Negatif adet veya Gacha ID.")
    raw_blue = fields[8] if len(fields) > 8 else ""
    extra = tuple(fields[15:20]) if len(fields) >= 16 else ()
    uncertain = False
    if len(extra) > 1:
        rate_norm = str(rate).lstrip("0")
        uncertain = any(
            not s.isdecimal() or s.lstrip("0") != rate_norm for s in extra[1:]
        )
    return Reward(
        active=bool(service),
        group=group,
        item_id=ident,
        rate=rate,
        quantity=qty,
        gacha_id=gacha,
        raw_blue=raw_blue,
        extra=extra,
        uncertain=uncertain,
        rate_scale=rate_scale,
    )


def _detect_rate_scale(candidates: list[Reward]) -> int:
    over = [r for r in candidates if r.rate > LIMIT]
    if not over:
        return LIMIT
    loss_sum = sum(r.rate for r in candidates if r.group == 2 and r.active)
    if loss_sum == LIMIT:
        return LIMIT
    for scale in (100000, 1000000):
        if loss_sum == scale:
            return scale
    max_rate = max(r.rate for r in over)
    if len(over) >= 2:
        if max_rate <= 100000:
            return 100000
        if max_rate <= 1000000:
            return 1000000
    return LIMIT


def _non_enc_sibling(archive: Archive, entry: Entry) -> Entry | None:
    lower = entry.name.casefold()
    if not lower.endswith("enc.txt"):
        return None
    stem = entry.name[:-7] + ".txt"
    cand = archive.lookup(stem, entry.folder)
    if cand and cand.path != entry.path:
        return cand
    return None


def table_rows(
    archive: Archive,
    entries: list[Entry],
    report: Report,
    kind: str,
    visited: set[str],
    *,
    with_meta: bool = False,
):
    """Follow explicitly referenced sub-files (.txt) and yield split tab rows."""
    work = deque(entries)
    while work:
        entry = work.popleft()
        if entry.path in visited:
            continue
        visited.add(entry.path)

        if kind == "item" and entry.name.endswith("enc.txt"):
            sibling = _non_enc_sibling(archive, entry)
            if sibling and sibling.path not in visited:
                work.append(sibling)
                continue
            if not archive.looks_like_text(entry):
                if entry.name not in report.diagnostics.itemdata_encrypted:
                    report.diagnostics.itemdata_encrypted.append(entry.name)
                report.warn("Bazı itemdata dosyaları şifreli. Çözülemeyen eşyalar ID ile gösteriliyor.")
                continue

        if kind == "item":
            report.diagnostics.itemdata_read += 1
        elif kind == "name":
            report.diagnostics.textdata_read += 1

        archive.progress(f"Okunuyor · {entry.name}")
        try:
            for line_no, line in enumerate(archive.lines(entry), start=1):
                ref = line.strip().strip('"')
                if "\t" not in ref and ref.lower().endswith(".txt"):
                    if kind == "item" and ref.casefold().endswith("enc.txt"):
                        enc_entry = archive.lookup(ref, entry.folder)
                        if enc_entry is not None:
                            sibling = _non_enc_sibling(archive, enc_entry)
                            if sibling and sibling.path not in visited:
                                work.append(sibling)
                                continue
                            if archive.looks_like_text(enc_entry) and enc_entry.path not in visited:
                                work.append(enc_entry)
                                continue
                        if ref not in report.diagnostics.itemdata_encrypted:
                            report.diagnostics.itemdata_encrypted.append(ref)
                        report.warn("Bazı itemdata dosyaları şifreli. Çözülemeyen eşyalar ID ile gösteriliyor.")
                        continue
                    linked = archive.lookup(ref, entry.folder)
                    if linked is None:
                        report.warn(f"{ref[:90]} bulunamadı.")
                    elif linked.path not in visited:
                        if kind == "item":
                            report.diagnostics.itemdata_listed += 1
                        work.append(linked)
                else:
                    cols = line.split("\t")
                    if with_meta:
                        yield entry, line_no, line, cols
                    else:
                        yield cols
        except (OSError, UnicodeError) as exc:
            report.warn(f"{entry.name} okunamadı ({type(exc).__name__}).")


def _extract_item_meta(row: list[str], source_file: str, from_unlisted: bool = False) -> ItemMeta | None:
    if len(row) < 6:
        return None
    ident = _parse_int(row[1])
    if ident is None or ident <= 0:
        return None
    code = row[2].strip()
    if not code or "\ufffd" in code:
        return None
    name_key = row[5].strip().upper()
    if not name_key.startswith("SN_"):
        name_key = ""
    desc_key = row[6].strip().upper() if len(row) > 6 else ""
    if not desc_key.startswith("SN_"):
        desc_key = ""
    type_id = None
    if len(row) > 12:
        tvals = [_parse_int(row[i]) for i in range(9, 13)]
        if all(v is not None for v in tvals):
            type_id = (tvals[0], tvals[1], tvals[2], tvals[3])  # type: ignore[assignment]
    country = _parse_int(row[14]) if len(row) > 14 else None
    rarity = _parse_int(row[15]) if len(row) > 15 else None
    level = _parse_int(row[33]) if len(row) > 33 else None
    item_class = _parse_int(row[61]) if len(row) > 61 else None
    return ItemMeta(
        item_id=ident,
        code=code,
        name_key=name_key,
        desc_key=desc_key,
        level=level,
        country=country,
        type_id=type_id,
        rarity=rarity,
        item_class=item_class,
        source_file=source_file,
        from_unlisted=from_unlisted,
    )


def item_table(
    archive: Archive,
    wanted: set[int],
    report: Report,
    *,
    allow_unlisted: bool = True,
) -> dict[int, ItemMeta]:
    """Load item metadata for wanted item IDs from itemdata.txt and resilient fallbacks."""
    items: dict[int, ItemMeta] = {}
    visited: set[str] = set()
    root = archive.lookup("itemdata.txt")

    def consume(entries: list[Entry], from_unlisted: bool = False) -> None:
        for entry, _, _, row in table_rows(archive, entries, report, "item", visited, with_meta=True):
            try:
                if len(row) < 6:
                    if not _is_header_row(row):
                        report.skipped += 1
                    continue
                ident = _parse_int(row[1])
                if ident is None:
                    if not _is_header_row(row):
                        report.skipped += 1
                    continue
                if ident not in wanted:
                    continue
                if from_unlisted and ident in items:
                    continue
                meta = _extract_item_meta(row, entry.name, from_unlisted=from_unlisted)
                if meta is None:
                    report.skipped += 1
                    continue
                if ident not in items or (not from_unlisted and row[0].strip() == "1"):
                    items[ident] = meta
            except (ValueError, IndexError):
                report.skipped += 1

    if root:
        consume([root], from_unlisted=False)
    else:
        # itemdata.txt missing -> automatically scan all itemdata_*.txt files!
        candidates = [
            e
            for e in archive.matching("itemdata")
            if e.name != "avataritemdata.txt"
        ]
        if candidates:
            report.warn("itemdata.txt bulunamadı; arşivdeki itemdata_*.txt dosyaları doğrudan tarandı.")
            consume(candidates, from_unlisted=True)
        else:
            report.warn("itemdata.txt bulunamadı. Ödüller ID ile gösteriliyor.")
            return {}

    # Recover any still-missing wanted IDs from unlisted itemdata_*.txt files
    missing_ids = wanted - items.keys()
    if allow_unlisted and missing_ids:
        unlisted = [
            e
            for e in archive.matching("itemdata")
            if e.path not in visited and e.name != "avataritemdata.txt"
        ]
        if unlisted:
            before = len(items)
            consume(unlisted, from_unlisted=True)
            recovered = len(items) - before
            if recovered > 0:
                report.diagnostics.itemdata_unlisted_recovered = recovered
                report.warn(
                    f"{recovered} eşya itemdata.txt listesinde olmayan itemdata_*.txt dosyalarından kurtarıldı."
                )

    if not items:
        if report.diagnostics.itemdata_encrypted:
            report.warn("itemdata şifreli. Ödüller ID ile gösteriliyor.")
        else:
            report.warn("itemdata okunamadı. Ödüller ID ile gösteriliyor.")
    elif len(items) < len(wanted):
        report.warn(f"{len(wanted) - len(items)} farklı eşya ID’si itemdata içinde bulunamadı.")
    return items


def _valid_name_token(value: str) -> bool:
    if not value:
        return False
    low = value.casefold()
    if low in ("0", "xxx", "null", "none"):
        return False
    if value.upper().startswith("SN_"):
        return False
    if "\ufffd" in value:
        return False
    return True


def item_name(row: list[str], column: int, lang: str = "auto") -> str:
    """Select localized item name from a textdata row with language preference and CJK guard."""
    if column == 1:
        tr_idx, en_idx = 12, 8
    elif column == 2:
        tr_idx, en_idx = 13, 9
    else:
        tr_idx, en_idx = None, None

    if tr_idx is not None and en_idx is not None:
        priority = (en_idx, tr_idx) if lang == "en" else (tr_idx, en_idx)
    else:
        priority = ()

    for idx in priority:
        if idx < len(row):
            name = row[idx].strip()
            if _valid_name_token(name):
                return name

    # Fallback pass 1: non-CJK strings containing Latin characters (prevents "HP +500 물약" winning!)
    cjk_fallback = ""
    for idx in range(column + 1, len(row)):
        if idx in priority:
            continue
        name = row[idx].strip()
        if not _valid_name_token(name):
            continue
        if CJK.search(name):
            if not cjk_fallback:
                cjk_fallback = name
            continue
        if LATIN.search(name):
            return name

    return cjk_fallback


def name_table(
    archive: Archive,
    items: dict[int, ItemMeta | tuple],
    report: Report,
    *,
    lang: str = "auto",
) -> dict[str, str]:
    """Resolve SN_ item names (and descriptions when present in the same rows)."""
    remaining_names: set[str] = set()
    wanted_descs: set[str] = set()
    for val in items.values():
        if isinstance(val, ItemMeta):
            if val.name_key:
                remaining_names.add(val.name_key)
            if val.desc_key:
                wanted_descs.add(val.desc_key)
        elif isinstance(val, tuple) and len(val) >= 2 and val[1]:
            remaining_names.add(val[1])

    if not remaining_names:
        return {}

    names: dict[str, str] = {}
    visited: set[str] = set()
    for prefix in (("textdata_object", "textdata_equip"), "textdata", None):
        if prefix is None:
            archive.scan()
            candidates = [
                e
                for e in archive.files.values()
                if e.name.startswith("textdata") and e.name.endswith(".txt") and e.path not in visited
            ]
        else:
            candidates = [e for e in archive.matching(prefix) if e.path not in visited]
        if not candidates:
            continue
        for row in table_rows(archive, candidates, report, "name", visited):
            idx = next(
                (i for i, field in enumerate(row[:4]) if field.strip().upper().startswith("SN_")),
                None,
            )
            if idx is None:
                continue
            key = row[idx].strip().upper()
            if key in remaining_names:
                value = item_name(row, idx, lang=lang)
                if value:
                    names[key] = value
                    remaining_names.remove(key)
                    if not remaining_names:
                        return names
            elif key in wanted_descs and key not in names:
                value = item_name(row, idx, lang=lang)
                if value:
                    names[key] = value

    if remaining_names:
        report.warn(f"{len(remaining_names)} ad bulunamadı. Eşya kodu gösteriliyor.")
    return names


def read_gacha_tree(archive: Archive, report: Report) -> list[GachaTreeNode]:
    entry = archive.lookup("refgachatreeforclientuidata.txt")
    if not entry:
        return []
    nodes: list[GachaTreeNode] = []
    report.diagnostics.has_gacha_tree = True
    try:
        for line in archive.lines(entry):
            cols = [c.strip() for c in line.split("\t")]
            if len(cols) < 9 or _is_header_row(cols):
                continue
            ints = [_parse_int(cols[i]) for i in (0, 1, 2, 3, 4, 5, 7)]
            if any(v is None for v in ints):
                continue
            max_deg = _parse_int(cols[9]) if len(cols) > 9 else 0
            nodes.append(
                GachaTreeNode(
                    active=bool(ints[0]),
                    type_id=(ints[1], ints[2], ints[3], ints[4]),  # type: ignore[arg-type]
                    root_id=ints[5] or 0,
                    root_key=cols[6],
                    sub_id=ints[6] or 0,
                    sub_key=cols[8],
                    max_degree=max_deg or 0,
                )
            )
    except (OSError, UnicodeError) as exc:
        report.warn(f"refgachatreeforclientuidata.txt okunamadı ({type(exc).__name__}).")
    report.diagnostics.tree_entries = len(nodes)
    return nodes


def read_gacha_npc_map(archive: Archive, report: Report) -> None:
    entry = archive.lookup("gachanpcmap.txt")
    if not entry:
        return
    try:
        for line in archive.lines(entry):
            report.diagnostics.npc_map_rows.append(line.strip())
    except (OSError, UnicodeError):
        pass


def _find_gacha_entries(archive: Archive) -> list[Entry]:
    primary = archive.lookup("gachaitemset.txt")
    if primary:
        return [primary]
    alt = archive.lookup("refgachaitemset.txt")
    if alt:
        return [alt]
    matches = archive.matching("gachaitemset")
    return matches


def read_archive(
    path,
    key: str = DEFAULT,
    progress=None,
    *,
    base_key: bytes = DEFAULT_BASE_KEY,
    lang: str = "auto",
    allow_unlisted_itemdata: bool = True,
) -> Report:
    self_test()
    with open(path, "rb") as stream:
        archive = Archive(stream, key, progress, base_key=base_key)
        gacha_entries = _find_gacha_entries(archive)
        if not gacha_entries:
            raise BadArchive("gachaitemset.txt bulunamadı.")

        diag = ArchiveDiagnostics(
            pk2_version=archive.version,
            key_mode=archive.key_label,
        )
        report = Report(
            source=gacha_entries[0].path,
            version=archive.version,
            path=str(path),
            language_mode=lang,
            diagnostics=diag,
        )

        archive.progress("Magic Pop ödülleri okunuyor…")
        visited_gacha: set[str] = set()
        candidates: list[tuple[Reward, str, int, str]] = []
        for entry, line_no, raw_line, cols in table_rows(
            archive, gacha_entries, report, "gacha", visited_gacha, with_meta=True
        ):
            if entry.path not in diag.gacha_files:
                diag.gacha_files.append(entry.path)
            if _is_header_row(cols):
                continue
            try:
                reward = parse_reward(raw_line, allow_any_positive_rate=True)
                candidates.append((reward, entry.name, line_no, raw_line))
            except (ValueError, IndexError) as exc:
                report.skipped += 1
                if len(diag.skipped_samples) < 50:
                    diag.skipped_samples.append(
                        SkippedRow(line_no, entry.name, str(exc) or "Geçersiz satır", raw_line[:140])
                    )

        scale = _detect_rate_scale([c[0] for c in candidates])
        report.rate_scale = scale
        diag.rate_scale = scale
        if scale != LIMIT:
            report.warn(f"Bu sunucu 10000 yerine {scale} oran ölçeği kullanıyor; yüzdeler buna göre hesaplandı.")

        for reward, fname, line_no, raw_line in candidates:
            if reward.rate > scale:
                report.skipped += 1
                if len(diag.skipped_samples) < 50:
                    diag.skipped_samples.append(
                        SkippedRow(line_no, fname, f"Oran {scale} üstünde ({reward.rate})", raw_line[:140])
                    )
                continue
            reward.rate_scale = scale
            report.rows.append(reward)

        diag.sets_found = report.groups()
        extra_sets = [g for g in diag.sets_found if g > 2]
        if extra_sets:
            report.warn(f"Standart Set 1/2 dışında ek Magic Pop setleri bulundu: {', '.join(map(str, extra_sets))}.")

        read_gacha_npc_map(archive, report)
        report.tree_nodes = read_gacha_tree(archive, report)
        tree_map: dict[tuple[int, int, int, int], list[GachaTreeNode]] | None = None
        if report.tree_nodes:
            tree_map = defaultdict(list)
            for node in report.tree_nodes:
                tree_map[node.type_id].append(node)

        if report.rows:
            items = item_table(
                archive,
                {row.item_id for row in report.rows},
                report,
                allow_unlisted=allow_unlisted_itemdata,
            )
            names = name_table(archive, items, report, lang=lang)
            for row in report.rows:
                row.resolve(items, names, tree_map)
        else:
            report.warn("Geçerli Magic Pop ödülü bulunamadı.")

        report.blocks = len(archive.seen)
        return report


def range_text(rows: list[Reward]) -> str:
    """Her set ayrı kalır. Aktif olmayan satırlar aralığı değiştirmez."""
    if not rows:
        return EMPTY
    parts = []
    groups = sorted({r.group for r in rows})
    for group in groups:
        subset = [r for r in rows if r.group == group and r.active]
        if not subset:
            continue
        rates = [(r.rate, r.rate_scale) for r in subset]
        lo_r, lo_s = min(rates, key=lambda x: x[0] / x[1])
        hi_r, hi_s = max(rates, key=lambda x: x[0] / x[1])
        text = percentage(lo_r, lo_s)
        if lo_r / lo_s != hi_r / hi_s:
            text += " – " + percentage(hi_r, hi_s)
        if any(r.uncertain for r in subset):
            text += " *"
        prefix = "Kayıp " if group == 2 else (f"Set {group} " if group > 2 else "")
        parts.append(prefix + text)
    return " / ".join(parts) or "yalnız pasif"


def overview(
    report: Report,
    *,
    item_type_filter: str = "Tümü",
    race_filter: str = "Tümü",
) -> tuple[list[tuple[str, str]], list[tuple[str, ...]]]:
    special: dict[str, list[Reward]] = {key: [] for key in CATEGORIES}
    by_degree: defaultdict[int | None, defaultdict[str, list[Reward]]] = defaultdict(
        lambda: defaultdict(list)
    )

    for row in report.rows:
        if row.category:
            special.setdefault(row.category, []).append(row)
        kind = row.seal or row.category
        if kind in SERIES:
            if item_type_filter != "Tümü" and row.item_type != item_type_filter:
                # Keep Luck/Steady stones visible only when item_type_filter is Tümü or Simya Taşı
                if kind not in ("Luck taşı", "Steady taşı") or item_type_filter != "Simya Taşı":
                    continue
            if race_filter != "Tümü" and row.race != race_filter:
                if kind not in ("Luck taşı", "Steady taşı"):
                    continue
            by_degree[row.degree][kind].append(row)

    incomplete = bool(report.rows) and any(not r.code for r in report.rows)

    def describe(rows: list[Reward]) -> str:
        return MISSING if not rows and incomplete else range_text(rows)

    cards = [(k, describe(v)) for k, v in special.items()]
    degrees = sorted(by_degree, key=lambda x: (x is None, x or 0))
    matrix = [
        (
            f"{dg}. derece" if dg is not None else MISSING,
            *(describe(by_degree[dg][kind]) for kind in SERIES),
        )
        for dg in degrees
    ]
    return cards, matrix


def compare_reports(report_a: Report, report_b: Report) -> DiffReport:
    """Compare two Magic Pop reports side-by-side matched by (group, code or id, raw_blue)."""

    def key_of(r: Reward) -> tuple[int, str, str]:
        ident = r.code.upper() if r.code else f"ID:{r.item_id}"
        return (r.group, ident, r.raw_blue.strip().lower())

    map_a: dict[tuple[int, str, str], Reward] = {}
    map_b: dict[tuple[int, str, str], Reward] = {}
    for r in report_a.rows:
        map_a.setdefault(key_of(r), r)
    for r in report_b.rows:
        map_b.setdefault(key_of(r), r)

    diff = DiffReport(path_a=report_a.path, path_b=report_b.path)
    all_keys = sorted(set(map_a) | set(map_b), key=lambda k: (k[0], k[1], k[2]))
    for k in all_keys:
        ra = map_a.get(k)
        rb = map_b.get(k)
        if ra and not rb:
            diff.only_a += 1
            diff.rows.append(
                DiffRow(
                    status="only_a",
                    group=ra.group,
                    code=ra.code or f"ID {ra.item_id}",
                    name=ra.label,
                    blue=ra.blue,
                    degree=ra.degree,
                    seal=ra.seal,
                    item_type=ra.item_type,
                    rate_a=ra.rate,
                    rate_b=None,
                    scale_a=ra.rate_scale,
                    scale_b=report_b.rate_scale,
                    active_a=ra.active,
                    active_b=None,
                    qty_a=ra.quantity,
                    qty_b=None,
                )
            )
        elif rb and not ra:
            diff.only_b += 1
            diff.rows.append(
                DiffRow(
                    status="only_b",
                    group=rb.group,
                    code=rb.code or f"ID {rb.item_id}",
                    name=rb.label,
                    blue=rb.blue,
                    degree=rb.degree,
                    seal=rb.seal,
                    item_type=rb.item_type,
                    rate_a=None,
                    rate_b=rb.rate,
                    scale_a=report_a.rate_scale,
                    scale_b=rb.rate_scale,
                    active_a=None,
                    active_b=rb.active,
                    qty_a=None,
                    qty_b=rb.quantity,
                )
            )
        elif ra and rb:
            pa = ra.rate / ra.rate_scale
            pb = rb.rate / rb.rate_scale
            changed = (
                abs(pa - pb) > 1e-12
                or ra.active != rb.active
                or ra.quantity != rb.quantity
            )
            status = "changed" if changed else "same"
            if changed:
                diff.changed += 1
            else:
                diff.same += 1
            diff.rows.append(
                DiffRow(
                    status=status,
                    group=ra.group,
                    code=ra.code or rb.code or f"ID {ra.item_id}",
                    name=ra.label or rb.label,
                    blue=ra.blue or rb.blue,
                    degree=ra.degree if ra.degree is not None else rb.degree,
                    seal=ra.seal or rb.seal,
                    item_type=ra.item_type or rb.item_type,
                    rate_a=ra.rate,
                    rate_b=rb.rate,
                    scale_a=ra.rate_scale,
                    scale_b=rb.rate_scale,
                    active_a=ra.active,
                    active_b=rb.active,
                    qty_a=ra.quantity,
                    qty_b=rb.quantity,
                )
            )
    return diff
