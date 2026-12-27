"""Command-line interface for Magic Pop Oran Okuyucu."""
from __future__ import annotations

import argparse
import sys

from .exporter import csv_export, diff_csv_export, json_export
from .models import TITLE, VERSION
from .parser import compare_reports, overview, read_archive
from .pk2 import DEFAULT, DEFAULT_BASE_KEY, parse_hex_bytes, self_test


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="MagicPopOranOkuyucu",
        description=f"{TITLE} v{VERSION} — Çevrimdışı, salt okunur Silkroad PK2 Magic Pop okuyucu.",
    )
    p.add_argument("pk2", nargs="?", help="Okunacak Media.pk2 dosyası (yalnızca GUI veya CLI için).")
    p.add_argument("--self-test", action="store_true", help="Blowfish öz testini (ve varsa PK2 + Tk testini) çalıştır.")
    p.add_argument("--summary", action="store_true", help="PK2 özet raporunu konsola yazdır.")
    p.add_argument("--csv", metavar="PATH", help="Tüm ödülleri CSV olarak kaydet.")
    p.add_argument("--json", metavar="PATH", help="Tüm raporu JSON olarak kaydet.")
    p.add_argument("--compare", metavar="PK2_B", help="İkinci bir Media.pk2 ile karşılaştır.")
    p.add_argument("--diff-csv", metavar="PATH", help="Karşılaştırma sonucunu CSV olarak kaydet.")
    p.add_argument("--server", default="", help="Dışa aktarma için sunucu adı.")
    p.add_argument("--key", default=DEFAULT, help="PK2 Blowfish anahtarı (metin, hex:... veya raw:...).")
    p.add_argument("--base-key", default="", help="İsteğe bağlı özel taban maskesi (hex).")
    p.add_argument("--lang", choices=("auto", "tr", "en"), default="auto", help="Eşya adı dil önceliği.")
    p.add_argument(
        "--strict-itemdata",
        action="store_true",
        help="itemdata.txt listesinde olmayan itemdata_*.txt dosyalarından kurtarma yapma.",
    )
    p.add_argument("--overwrite", action="store_true", help="Mevcut çıktı dosyasının üzerine yaz.")
    return p


def print_summary(report) -> None:
    diag = report.diagnostics
    print(f"{TITLE} v{VERSION}")
    print(f"Arşiv: {report.path}")
    print(f"Kaynak: {report.source} | PK2: 0x{report.version:08X} | Anahtar: {diag.key_mode} | Ölçek: {report.rate_scale}")
    print(
        f"Satırlar: {len(report.rows)} (Aktif: {sum(r.active for r in report.rows)}) | "
        f"Atlanan: {report.skipped} | Setler: {diag.sets_found}"
    )
    print(report.loss_text())
    cards, matrix = overview(report)
    print("\nÖzel Ödüller:")
    for label, rate in cards:
        print(f"  - {label}: {rate}")
    if matrix:
        print("\nDerece Matrisi (Derece | Star | Moon | Sun | Nova | Luck | Steady):")
        for row in matrix:
            print("  " + " | ".join(row))
    if diag.has_gacha_tree:
        print(f"\nMagic Pop UI Ağacı: {diag.tree_entries} düğüm okundu.")
    if diag.npc_map_rows:
        print(f"NPC Haritası: {len(diag.npc_map_rows)} satır ({diag.npc_map_rows[0]})")
    if report.warnings:
        print("\nUyarılar:")
        for w in report.warnings:
            print(f"  ! {w}")


def run_cli(argv: list[str] | None = None) -> int | None:
    """Handle CLI flags. Returns exit code if CLI mode handled the invocation, else None for GUI."""
    args_list = list(sys.argv[1:] if argv is None else argv)
    # No CLI flags -> launch GUI (possibly with a positional .pk2 file)
    cli_flags = {
        "--self-test",
        "--summary",
        "--csv",
        "--json",
        "--compare",
        "--diff-csv",
        "-h",
        "--help",
    }
    if not any(tok in cli_flags or tok.startswith(("--csv=", "--json=", "--compare=", "--diff-csv=")) for tok in args_list):
        return None

    parser = build_parser()
    args = parser.parse_args(args_list)
    if sys.stdout and hasattr(sys.stdout, "reconfigure"):
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except Exception:
            pass

    base_key = parse_hex_bytes(args.base_key, "Taban maskesi") if args.base_key else DEFAULT_BASE_KEY

    if args.self_test:
        result = self_test()
        if sys.stdout:
            print(result)
        if args.pk2:
            import tkinter as tk
            from .gui import App

            report = read_archive(
                args.pk2,
                key=args.key,
                base_key=base_key,
                lang=args.lang,
                allow_unlisted_itemdata=not args.strict_itemdata,
            )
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
        return 0

    if not args.pk2:
        parser.error("CLI işlemi için bir Media.pk2 yolu belirtin.")

    report = read_archive(
        args.pk2,
        key=args.key,
        base_key=base_key,
        lang=args.lang,
        allow_unlisted_itemdata=not args.strict_itemdata,
    )

    if args.summary:
        print_summary(report)

    if args.csv:
        csv_export(args.csv, report, server=args.server, overwrite=args.overwrite)
        print(f"CSV kaydedildi: {args.csv}")

    if args.json:
        json_export(args.json, report, server=args.server, overwrite=args.overwrite)
        print(f"JSON kaydedildi: {args.json}")

    if args.compare:
        report_b = read_archive(
            args.compare,
            key=args.key,
            base_key=base_key,
            lang=args.lang,
            allow_unlisted_itemdata=not args.strict_itemdata,
        )
        diff = compare_reports(report, report_b)
        print(
            f"\nKarşılaştırma: Değişen={diff.changed}, Sadece A={diff.only_a}, "
            f"Sadece B={diff.only_b}, Aynı={diff.same}"
        )
        if args.diff_csv:
            diff_csv_export(args.diff_csv, diff, overwrite=args.overwrite)
            print(f"Karşılaştırma CSV kaydedildi: {args.diff_csv}")

    return 0
