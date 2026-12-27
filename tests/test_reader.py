"""Comprehensive unit, synthetic PK2, CLI, and headless GUI tests for Magic Pop Oran Okuyucu."""
from __future__ import annotations

import codecs
import csv
import io
import json
import math
import struct
import sys
import tempfile
import time
import tkinter as tk
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import MagicPopOranOkuyucu as m
from magic_pop_reader.cli import run_cli
from magic_pop_reader.exporter import csv_export, diff_csv_export, json_export
from magic_pop_reader.models import cards50, cards90, prob_after_cards
from magic_pop_reader.parser import compare_reports, item_name, overview, read_archive
from magic_pop_reader.pk2 import BLOCK, DEFAULT, DEFAULT_BASE_KEY, KeyMismatch, check_bytes, make_cipher, swap_words

GACHA = "GachaItemSET.TXT"
SWORD = "ITEM_CH_SWORD_08_A_RARE"
FLAG = "ITEM_MALL_GOLDDRAGONFLAG"
BONUS = "[BIIV]<M:str,1,3><M:int,1,3><O:3>"


def tsv(*fields) -> str:
    return "\t".join(map(str, fields))


def reward_line(i, p, group=1, active=1, bonus="xxx", extra=(), minimal=False) -> str:
    if minimal:
        return tsv(active, group, i, p, 1, i + 2)
    return tsv(active, group, i, p, 10, i + 2, 0, 1, bonus, 0, "xxx", 0, "xxx", 0, "xxx", *extra)


def item_line(
    i: int,
    code: str,
    *,
    country: int = 0,
    type_id: tuple[int, int, int, int] = (3, 1, 6, 2),
    rarity: int = 2,
    req_lv: int = 64,
    item_class: int = 22,
) -> str:
    cols = ["0"] * 65
    cols[0] = "1"
    cols[1] = str(i)
    cols[2] = code
    cols[5] = f"SN_KEY{i}"
    cols[6] = f"SN_DESC{i}"
    cols[9], cols[10], cols[11], cols[12] = map(str, type_id)
    cols[14] = str(country)
    cols[15] = str(rarity)
    cols[33] = str(req_lv)
    cols[61] = str(item_class)
    return tsv(*cols)


def text_line(i: int, fields: dict[int, str], modern: bool = False) -> str:
    row = ["0"] * 15
    row[0] = "1"
    if modern:
        row[1] = str(10000 + i)
    row[2 if modern else 1] = f"SN_KEY{i}"
    for col, word in fields.items():
        row[col] = word
    return tsv(*row)


def build_pk2(
    path: Path,
    files: dict[str, str | bytes],
    *,
    root_files: dict[str, str | bytes] | None = None,
    fault: str | None = None,
    encrypt_key: str | None = None,
    base_key: bytes = DEFAULT_BASE_KEY,
) -> Path:
    offset = lambda n: 256 + BLOCK * n
    data = bytearray(offset(5))
    struct.pack_into("<30sIB", data, 0, b"JoyMax File Manager!\n", 0x01000002, 1 if encrypt_key else 0)

    def entry(block, slot, kind, key, pos, size=0, link=0):
        struct.pack_into(
            "<B89s16xQIQ2x",
            data,
            offset(block) + slot * 128,
            kind,
            key.encode("cp949"),
            pos,
            size,
            link,
        )

    for n, key in enumerate(["SeRvEr_DeP", "SiLkRoAd", "TEXTDATA"]):
        entry(n, 0, 1, key, offset(n + 1))
    entry(3, 0, 1, ".", offset(3))
    entry(3, 1, 1, "..", offset(2))
    entry(3, 2, 2, "가.bin", offset(5), 0, 2**62)
    entry(3, 19, 0, "", 0, 0, 2**62 if fault == "chain" else offset(4))
    entry(4, 19, 0, "", 0, 0, offset(3))

    for block, mapping in ((0, root_files or {}), (4, files)):
        for slot, (key, content) in enumerate(mapping.items(), start=1):
            assert slot < 19
            raw = content if isinstance(content, bytes) else b"\xff\xfe" + content.encode("utf-16le")
            count = len(raw) + (1 if fault == "size" and key == GACHA else 0)
            entry(block, slot, 2, key, len(data), count)
            data.extend(raw)

    if encrypt_key:
        cipher = make_cipher(encrypt_key, base_key)
        data[35:38] = check_bytes(cipher)[:3]
        for blk in range(5):
            pos = offset(blk)
            data[pos : pos + BLOCK] = swap_words(cipher.encrypt(swap_words(bytes(data[pos : pos + BLOCK]))))

    if fault == "signature":
        data[:30] = bytes(30)
    if fault == "short":
        data = data[:280]

    path.write_bytes(data)
    return path


class TestMagicPopReader(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def test_blowfish_kat_and_keys(self):
        self.assertEqual(m.self_test(), "d8da30cf32e671fc2b3af9c1b9e93811")
        # Known key auto-probe (169842)
        pk_auto = build_pk2(
            self.tmp / "auto_key.pk2",
            {GACHA: reward_line(7201, 250), "itemdata.txt": item_line(7201, SWORD)},
            encrypt_key="169842",
        )
        rep = read_archive(pk_auto)
        self.assertEqual(len(rep.rows), 1)
        self.assertIn("169842", rep.diagnostics.key_mode)

        # Custom key + custom base key
        custom_mask = bytes.fromhex("11 22 33 44 55 66 77 88 99 AA")
        pk_custom = build_pk2(
            self.tmp / "custom_key.pk2",
            {GACHA: reward_line(7201, 250), "itemdata.txt": item_line(7201, SWORD)},
            encrypt_key="MyPrivateKey99",
            base_key=custom_mask,
        )
        with self.assertRaises(KeyMismatch):
            read_archive(pk_custom)
        rep2 = read_archive(pk_custom, key="MyPrivateKey99", base_key=custom_mask)
        self.assertEqual(rep2.rows[0].code, SWORD)

    def test_universal_encodings(self):
        # UTF-16BE with BOM, BOM-less UTF-16LE, CP1254 Turkish ANSI
        gacha_bomless_le = reward_line(7201, 500).encode("utf-16le")
        item_utf16be = codecs.BOM_UTF16_BE + item_line(7201, SWORD).encode("utf-16be")
        name_cp1254 = text_line(7201, {12: "Şimşek Kılıcı ĞÜŞÖÇ"}).encode("cp1254")
        pk = build_pk2(
            self.tmp / "encodings.pk2",
            {
                GACHA: gacha_bomless_le,
                "itemdata.txt": item_utf16be,
                "textdata_object.txt": name_cp1254,
            },
        )
        rep = read_archive(pk)
        self.assertEqual(len(rep.rows), 1)
        self.assertEqual(rep.rows[0].name, "Şimşek Kılıcı ĞÜŞÖÇ")

    def test_sets_subfiles_headers_minimal_and_scales(self):
        # Sub-file include in gachaitemset.txt + header + Set 3 + 6-col minimal row + 100000 scale
        gacha_main = "Service\tSet_ID\tRefItemID\tRatio\tCount\tGacha_ID\r\ngacha_part1.txt\r\ngacha_part2.txt"
        part1 = "\r\n".join(
            [
                reward_line(7201, 25000, group=1, minimal=True),
                reward_line(7202, 50000, group=3, minimal=True),
            ]
        )
        part2 = reward_line(7203, 100000, group=2)
        pk = build_pk2(
            self.tmp / "scale100k.pk2",
            {
                GACHA: gacha_main,
                "gacha_part1.txt": part1,
                "gacha_part2.txt": part2,
                "itemdata.txt": "\n".join(
                    [
                        item_line(7201, SWORD),
                        item_line(7202, "ITEM_CH_BOW_08_B_RARE"),
                        item_line(7203, "ITEM_ETC_SUMMON_FLOWER_01", type_id=(3, 3, 3, 20), rarity=0, item_class=1),
                    ]
                ),
            },
        )
        rep = read_archive(pk)
        self.assertEqual(rep.rate_scale, 100000)
        self.assertEqual(rep.skipped, 0)
        self.assertEqual(rep.groups(), [1, 2, 3])
        self.assertEqual(rep.loss_total, 100000)
        # Summon flower must NOT get a bogus degree!
        flower = next(r for r in rep.rows if r.item_id == 7203)
        self.assertIsNone(flower.degree)

    def test_isolated_corrupt_rate_still_skipped(self):
        pk = build_pk2(
            self.tmp / "corrupt.pk2",
            {
                GACHA: "\n".join(
                    [
                        reward_line(7201, 250, group=1),
                        reward_line(7202, 10000, group=2),
                        reward_line(7203, 10001, group=1),
                        "1\t1",
                    ]
                ),
                "itemdata.txt": item_line(7201, SWORD),
            },
        )
        rep = read_archive(pk)
        self.assertEqual(rep.rate_scale, 10000)
        self.assertEqual(len(rep.rows), 2)
        self.assertEqual(rep.skipped, 2)
        self.assertEqual(len(rep.diagnostics.skipped_samples), 2)

    def test_itemdata_missing_unlisted_and_enc_sibling(self):
        # Case 1: itemdata.txt completely missing -> scans itemdata_*.txt
        pk1 = build_pk2(
            self.tmp / "no_index.pk2",
            {
                GACHA: reward_line(7201, 250),
                "itemdata_5000.txt": item_line(7201, SWORD),
            },
        )
        rep1 = read_archive(pk1)
        self.assertEqual(rep1.rows[0].code, SWORD)

        # Case 2: unlisted itemdata recovery on vs strict off
        pk2 = build_pk2(
            self.tmp / "unlisted.pk2",
            {
                GACHA: "\n".join([reward_line(7201, 250), reward_line(7207, 500)]),
                "itemdata.txt": "itemdata_1.txt",
                "itemdata_1.txt": item_line(7201, SWORD),
                "itemdata_2.txt": item_line(7207, "ITEM_CH_BOW_09_C_RARE", item_class=25),
            },
        )
        rep_auto = read_archive(pk2, allow_unlisted_itemdata=True)
        by_id = {r.item_id: r for r in rep_auto.rows}
        self.assertEqual(by_id[7207].code, "ITEM_CH_BOW_09_C_RARE")
        self.assertTrue(by_id[7207].recovered_unlisted)
        self.assertEqual(rep_auto.diagnostics.itemdata_unlisted_recovered, 1)

        rep_strict = read_archive(pk2, allow_unlisted_itemdata=False)
        by_id_s = {r.item_id: r for r in rep_strict.rows}
        self.assertEqual(by_id_s[7207].code, "")

        # Case 3: enc.txt with unencrypted sibling -> recovers automatically!
        pk3 = build_pk2(
            self.tmp / "enc_sibling.pk2",
            {
                GACHA: reward_line(7201, 250),
                "itemdata.txt": "itemdata_5000enc.txt",
                "itemdata_5000enc.txt": b"\x00\xff\x81\x13\x99\xaa\xbb\xcc",
                "itemdata_5000.txt": item_line(7201, SWORD),
            },
        )
        rep3 = read_archive(pk3)
        self.assertEqual(rep3.rows[0].code, SWORD)
        self.assertEqual(rep3.diagnostics.itemdata_encrypted, [])

        # Case 4: truly encrypted enc.txt with no sibling -> warns cleanly
        pk4 = build_pk2(
            self.tmp / "enc_only.pk2",
            {
                GACHA: reward_line(7201, 250),
                "itemdata.txt": "itemdata_5000enc.txt",
                "itemdata_5000enc.txt": b"\x00\xff\x81\x13\x99\xaa\xbb\xcc",
            },
        )
        rep4 = read_archive(pk4)
        self.assertEqual(rep4.rows[0].label, "ID 7201")
        self.assertIn("itemdata_5000enc.txt", rep4.diagnostics.itemdata_encrypted)

    def test_language_priority_and_cjk_guard(self):
        # Modern format (col 2 = SN_KEY): Korean in col 3 contains "HP +500", English in col 9, Turkish in col 13
        row = ["1", "999", "SN_TEST", "HP +500 물약", "0", "0", "0", "0", "0", "HP Potion", "0", "0", "0", "Can İksiri"]
        self.assertEqual(item_name(row, 2, lang="auto"), "Can İksiri")
        self.assertEqual(item_name(row, 2, lang="tr"), "Can İksiri")
        self.assertEqual(item_name(row, 2, lang="en"), "HP Potion")

        # Missing Turkish (col 13 = "0"): MUST pick English col 9, NEVER Korean col 3 with "HP"!
        row_en = ["1", "999", "SN_TEST", "HP +500 물약", "0", "0", "0", "0", "0", "HP Potion", "0", "0", "0", "0"]
        self.assertEqual(item_name(row_en, 2, lang="auto"), "HP Potion")

    def test_classification_adv_elixir_roc_and_gacha_tree(self):
        pk = build_pk2(
            self.tmp / "tree_cls.pk2",
            {
                GACHA: "\n".join(
                    [
                        reward_line(101, 100, group=1),
                        reward_line(102, 250, group=1, bonus="[BIIV]<M:strv,1,5><M:intv,1,5><O:0>"),
                        reward_line(103, 50, group=1),
                    ]
                ),
                "itemdata.txt": "\n".join(
                    [
                        item_line(
                            101,
                            "ITEM_ETC_ARCHEMY_UPPER_REINFORCE_RECIPE_WE_B_9",
                            country=3,
                            type_id=(3, 3, 10, 4),
                            rarity=1,
                            req_lv=0,
                            item_class=9,
                        ),
                        item_line(
                            102,
                            "ITEM_ETC_GACHA_ROC_M",
                            country=3,
                            type_id=(3, 1, 13, 4),
                            rarity=0,
                            req_lv=0,
                            item_class=1,
                        ),
                        item_line(
                            103,
                            "ITEM_CH_SWORD_12_A_RARE",
                            country=0,
                            type_id=(3, 1, 6, 2),
                            rarity=2,
                            req_lv=111,
                            item_class=34,
                        ),
                    ]
                ),
                "refgachatreeforclientuidata.txt": "\n".join(
                    [
                        "1\t3\t3\t10\t4\t700\tUIIT_ETC\t703\tUIIT_ELIXIR\t0",
                        "1\t3\t1\t6\t2\t100\tUIIT_WEP\t101\tUIIT_SWORD\t11",
                    ]
                ),
                "gachanpcmap.txt": "1\t9251\t1\t2\t3\t4",
            },
        )
        rep = read_archive(pk)
        by_id = {r.item_id: r for r in rep.rows}
        # Adv Elixir single-digit degree 9
        self.assertEqual(by_id[101].degree, 9)
        self.assertEqual(by_id[101].category, "Adv Elixir")
        self.assertTrue(by_id[101].tree_visible)
        # Roc Insignia 5/5 (not in tree -> tree_visible False, degree None)
        self.assertIsNone(by_id[102].degree)
        self.assertEqual(by_id[102].category, "Roc Nişanı 5/5")
        self.assertFalse(by_id[102].tree_visible)
        # 12D sword exceeds max_degree 11 -> tree_visible False
        self.assertEqual(by_id[103].degree, 12)
        self.assertEqual(by_id[103].seal, "Nova")
        self.assertFalse(by_id[103].tree_visible)
        cards, _ = overview(rep)
        card_keys = [k for k, _ in cards]
        self.assertIn("Adv Elixir", card_keys)
        self.assertIn("Roc Nişanı 5/5", card_keys)

    def test_probability_math(self):
        self.assertIsNone(cards50(0))
        self.assertEqual(cards50(10000), 1)
        self.assertEqual(cards50(25), 277)
        self.assertEqual(cards90(25), 920)
        self.assertAlmostEqual(prob_after_cards(25, 277), 0.5, places=2)
        self.assertAlmostEqual(prob_after_cards(25, 920), 0.9, places=2)
        self.assertEqual(prob_after_cards(0, 100), 0.0)
        self.assertEqual(prob_after_cards(10000, 1), 1.0)

    def test_compare_and_exports_and_cli(self):
        pk_a = build_pk2(
            self.tmp / "a.pk2",
            {
                GACHA: "\n".join([reward_line(1, 25), reward_line(2, 100), reward_line(3, 10000, group=2)]),
                "itemdata.txt": "\n".join(
                    [
                        item_line(1, SWORD),
                        item_line(2, "ITEM_CH_BOW_08_B_RARE"),
                        item_line(3, "ITEM_ETC_SPEED_SCROLL", type_id=(3, 3, 13, 1), rarity=0, item_class=1),
                    ]
                ),
            },
        )
        pk_b = build_pk2(
            self.tmp / "b.pk2",
            {
                GACHA: "\n".join([reward_line(10, 4000), reward_line(30, 10000, group=2), reward_line(40, 50)]),
                "itemdata.txt": "\n".join(
                    [
                        item_line(10, SWORD),
                        item_line(30, "ITEM_ETC_SPEED_SCROLL", type_id=(3, 3, 13, 1), rarity=0, item_class=1),
                        item_line(40, "ITEM_MALL_AVATAR_M_NASRUN_UNIQUE", type_id=(3, 1, 14, 1), rarity=0, item_class=1),
                    ]
                ),
            },
        )
        rep_a = read_archive(pk_a)
        rep_b = read_archive(pk_b)
        diff = compare_reports(rep_a, rep_b)
        self.assertEqual((diff.changed, diff.only_a, diff.only_b, diff.same), (1, 1, 1, 1))

        csv_out = self.tmp / "out.csv"
        json_out = self.tmp / "out.json"
        diff_out = self.tmp / "diff.csv"
        csv_export(csv_out, rep_a, server="=1+1")
        raw_csv = csv_out.read_bytes()
        self.assertTrue(raw_csv.startswith(codecs.BOM_UTF8))
        rows = list(csv.reader(io.StringIO(raw_csv.decode("utf-8-sig")), delimiter=";"))
        self.assertEqual(rows[2][0], "'=1+1")

        json_export(json_out, rep_a, server="TestSrv")
        parsed = json.loads(json_out.read_text("utf-8"))
        self.assertEqual(parsed["totals"]["rows"], 3)
        self.assertEqual(parsed["server"], "TestSrv")

        diff_csv_export(diff_out, diff)
        self.assertTrue(diff_out.exists())

        # CLI smoke test
        cli_csv = self.tmp / "cli.csv"
        cli_json = self.tmp / "cli.json"
        rc = run_cli(["--summary", "--csv", str(cli_csv), "--json", str(cli_json), "--compare", str(pk_b), str(pk_a)])
        self.assertEqual(rc, 0)
        self.assertTrue(cli_csv.exists() and cli_json.exists())

    def test_faulty_archives_rejected(self):
        for fault in ("size", "chain", "short", "signature"):
            with self.subTest(fault=fault):
                pk = build_pk2(self.tmp / f"fault_{fault}.pk2", {GACHA: reward_line(1, 100)}, fault=fault)
                with self.assertRaises(ValueError):
                    read_archive(pk)

    def test_headless_gui_smoke(self):
        pk_a = build_pk2(
            self.tmp / "gui_a.pk2",
            {
                GACHA: "\n".join(
                    [
                        reward_line(7201, 25, bonus=BONUS),
                        reward_line(7202, 50, group=3),
                        reward_line(7203, 10000, group=2),
                    ]
                ),
                "itemdata.txt": "\n".join(
                    [
                        item_line(7201, SWORD),
                        item_line(7202, "ITEM_MALL_AVATAR_M_NASRUN_UNIQUE", type_id=(3, 1, 14, 1), rarity=0, item_class=1),
                        item_line(7203, "ITEM_ETC_SPEED_SCROLL", type_id=(3, 3, 13, 1), rarity=0, item_class=1),
                    ]
                ),
                "textdata_object.txt": text_line(7201, {8: "Devil Sword", 12: "Şeytan Kılıcı"}),
            },
        )
        root = tk.Tk()
        root.withdraw()
        errors = []
        root.report_callback_exception = lambda *exc: errors.append(exc)
        try:
            app = m.App(root)
            app.start(str(pk_a))
            deadline = time.time() + 10
            while app.busy and time.time() < deadline:
                root.update()
                time.sleep(0.01)
            self.assertFalse(app.busy)
            self.assertIsNotNone(app.report)
            self.assertEqual(len(app.report.rows), 3)

            # Exercise tabs, filters, simulator, and theme toggle
            app.tabs.select(app.pages["win"])
            root.update()
            time.sleep(0.15)
            root.update()
            self.assertEqual(len(app.shown[1]), 1)
            app.tables[1].selection_set("0")
            app.show_row(1)
            app.sim_cards.set("277")
            root.update()
            self.assertIn("%50", app.sim_result.get())

            app.toggle_theme()
            root.update()
            self.assertEqual(app.theme_name, "dark")
            app.toggle_theme()
            root.update()
            self.assertEqual(errors, [])
        finally:
            root.destroy()


if __name__ == "__main__":
    unittest.main(verbosity=2)
