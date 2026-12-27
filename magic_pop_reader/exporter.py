"""Safe CSV, JSON, diff CSV, and clipboard TSV exporters."""
from __future__ import annotations

import csv
import json
from dataclasses import asdict
from pathlib import Path

from .models import (
    MISSING,
    NOTE,
    WARNING,
    DiffReport,
    Report,
    Reward,
    average,
    cards50,
    cards90,
    decimal,
    percentage,
)
from .parser import overview


def excel_text(value):
    """Prevent spreadsheet formula injection for untrusted PK2/server text."""
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


def _guard_output_path(path, ext: str, source_paths: tuple[str, ...] = ()) -> Path:
    target = Path(path)
    if target.suffix.lower() != ext or ":" in target.name:
        raise ValueError(f"Yalnız {ext} uzantılı bir ad seçin.")
    resolved = target.resolve()
    for src in source_paths:
        if src and resolved == Path(src).resolve():
            raise ValueError("Kaynak dosyasına yazılamaz.")
    return target


def _set_label(group: int) -> str:
    if group == 1:
        return "Kazanma"
    if group == 2:
        return "Kaybetme"
    return f"Set {group}"


def csv_export(path, report: Report, server: str = "", *, overwrite: bool = False) -> None:
    target = _guard_output_path(path, ".csv", (report.path,))
    mode = "w" if overwrite else "x"
    loss_total = report.loss_total
    with target.open(mode, encoding="utf-8-sig", newline="") as out:
        writer = csv.writer(out, delimiter=";")
        writer.writerow([WARNING])
        writer.writerow(
            [
                "Sunucu",
                "Set",
                "Gacha ID",
                "Eşya ID",
                "Ad",
                "Kod",
                "Tür",
                "Irk",
                "Etiket",
                "Derece",
                "Mühür",
                "İstenen seviye",
                f"Oran / {report.rate_scale}",
                "Oran %",
                "Etkin pay %",
                "Ortalama kart",
                "%50 için kart",
                "%90 için kart",
                "Adet",
                "Mavi özellik",
                "Ham özellik",
                "Aktif",
                "UI Ağacı",
                "Uyarı",
                "Ek 15",
                "Ek 16",
                "Ek 17",
                "Ek 18",
                "Ek 19",
            ]
        )
        for r in report.rows:
            avg = threshold50 = threshold90 = ""
            eff_share = ""
            if r.group == 1:
                avg = decimal(average(r.rate, r.rate_scale), 6) if r.rate else "çıkmaz"
                threshold50 = cards50(r.rate, r.rate_scale) if r.rate else "çıkmaz"
                threshold90 = cards90(r.rate, r.rate_scale) if r.rate else "çıkmaz"
            elif r.group == 2 and r.active and loss_total > 0:
                eff_share = decimal(r.rate * 100 / loss_total, 4)
            tree_str = (
                "Görünür"
                if r.tree_visible is True
                else "Gizli"
                if r.tree_visible is False
                else ""
            )
            extras = list(r.extra[:5]) + [""] * max(0, 5 - len(r.extra))
            values = [
                server,
                _set_label(r.group),
                r.gacha_id,
                r.item_id,
                r.name,
                r.code or MISSING,
                r.item_type,
                r.race,
                r.category,
                r.degree,
                r.seal,
                r.level,
                r.rate,
                decimal(r.rate * 100 / r.rate_scale, 4 if r.rate_scale > 10000 else 2)
                if r.rate
                else "çıkmaz",
                eff_share,
                avg,
                threshold50,
                threshold90,
                r.quantity,
                r.blue,
                r.raw_blue,
                "Evet" if r.active else "Hayır",
                tree_str,
                r.notice,
                *extras,
            ]
            writer.writerow([excel_text(v) for v in values])
        writer.writerow([])
        writer.writerow([report.loss_text()])
        writer.writerow([NOTE])
        writer.writerow(["Atlanan satır", report.skipped])
        for warning in report.warnings:
            writer.writerow([excel_text(warning)])


def json_export(path, report: Report, server: str = "", *, overwrite: bool = False) -> None:
    target = _guard_output_path(path, ".json", (report.path,))
    mode = "w" if overwrite else "x"
    cards, matrix = overview(report)
    loss_total = report.loss_total
    payload = {
        "warning": WARNING,
        "server": server,
        "source": report.source,
        "path": report.path,
        "pk2_version": f"0x{report.version:08X}",
        "rate_scale": report.rate_scale,
        "language_mode": report.language_mode,
        "totals": {
            "rows": len(report.rows),
            "active": sum(r.active for r in report.rows),
            "skipped": report.skipped,
            "sets": {str(g): sum(r.group == g for r in report.rows) for g in report.groups()},
            "loss_active_total": loss_total,
        },
        "overview": {
            "cards": [{"label": k, "rate": v} for k, v in cards],
            "matrix": [list(row) for row in matrix],
        },
        "diagnostics": {
            "key_mode": report.diagnostics.key_mode,
            "blocks_read": report.blocks,
            "gacha_files": report.diagnostics.gacha_files,
            "itemdata_listed": report.diagnostics.itemdata_listed,
            "itemdata_read": report.diagnostics.itemdata_read,
            "itemdata_unlisted_recovered": report.diagnostics.itemdata_unlisted_recovered,
            "itemdata_encrypted": report.diagnostics.itemdata_encrypted,
            "textdata_read": report.diagnostics.textdata_read,
            "has_gacha_tree": report.diagnostics.has_gacha_tree,
            "tree_entries": report.diagnostics.tree_entries,
            "npc_map_rows": report.diagnostics.npc_map_rows,
            "skipped_samples": [asdict(s) for s in report.diagnostics.skipped_samples],
        },
        "warnings": list(report.warnings),
        "rows": [
            {
                "set": r.group,
                "set_label": _set_label(r.group),
                "active": r.active,
                "gacha_id": r.gacha_id,
                "item_id": r.item_id,
                "name": r.name,
                "label": r.label,
                "code": r.code,
                "item_type": r.item_type,
                "sub_type": r.sub_type,
                "race": r.race,
                "category": r.category,
                "degree": r.degree,
                "seal": r.seal,
                "level": r.level,
                "rate": r.rate,
                "rate_scale": r.rate_scale,
                "rate_pct": round(r.rate * 100 / r.rate_scale, 6) if r.rate else 0.0,
                "avg_cards": round(average(r.rate, r.rate_scale), 4) if r.group == 1 and r.rate else None,
                "cards_50": cards50(r.rate, r.rate_scale) if r.group == 1 and r.rate else None,
                "cards_90": cards90(r.rate, r.rate_scale) if r.group == 1 and r.rate else None,
                "effective_share_pct": (
                    round(r.rate * 100 / loss_total, 4)
                    if r.group == 2 and r.active and loss_total > 0
                    else None
                ),
                "quantity": r.quantity,
                "blue": r.blue,
                "raw_blue": r.raw_blue,
                "tree_visible": r.tree_visible,
                "uncertain": r.uncertain,
                "extra": list(r.extra),
                "notice": r.notice,
            }
            for r in report.rows
        ],
    }
    with target.open(mode, encoding="utf-8") as out:
        json.dump(payload, out, ensure_ascii=False, indent=2)


def diff_csv_export(path, diff: DiffReport, *, overwrite: bool = False) -> None:
    target = _guard_output_path(path, ".csv", (diff.path_a, diff.path_b))
    mode = "w" if overwrite else "x"
    status_tr = {
        "changed": "Değişti",
        "only_a": "Sadece A",
        "only_b": "Sadece B",
        "same": "Aynı",
    }
    with target.open(mode, encoding="utf-8-sig", newline="") as out:
        writer = csv.writer(out, delimiter=";")
        writer.writerow(["Kaynak A", diff.path_a, "Kaynak B", diff.path_b])
        writer.writerow(
            ["Durum", "Set", "Ad", "Kod", "Tür", "Derece", "Mühür", "Mavi", "Oran A", "Oran B", "Fark"]
        )
        for r in diff.rows:
            writer.writerow(
                [
                    excel_text(v)
                    for v in (
                        status_tr.get(r.status, r.status),
                        _set_label(r.group),
                        r.name,
                        r.code,
                        r.item_type,
                        r.degree if r.degree is not None else "",
                        r.seal,
                        r.blue,
                        r.rate_a_text,
                        r.rate_b_text,
                        r.delta_text,
                    )
                ]
            )


def reward_to_tsv(r: Reward) -> str:
    return "\t".join(
        str(v)
        for v in (
            r.label,
            r.code or MISSING,
            r.item_type,
            r.degree if r.degree is not None else "—",
            r.seal or "—",
            percentage(r.rate, r.rate_scale),
            r.quantity,
            r.blue or "—",
            "Aktif" if r.active else "Pasif",
        )
    )
