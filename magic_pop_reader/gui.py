"""Professional Tkinter desktop application for Magic Pop Oran Okuyucu."""
from __future__ import annotations

import math
import queue
import threading
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from .exporter import csv_export, diff_csv_export, json_export, reward_to_tsv
from .models import (
    CATEGORIES,
    EMPTY,
    LIMIT,
    MISSING,
    NOTE,
    SERIES,
    TITLE,
    VERSION,
    WARNING,
    DiffReport,
    Report,
    Reward,
    average,
    cards50,
    cards90,
    decimal,
    percentage,
    plain,
    prob_after_cards,
)
from .parser import compare_reports, overview, read_archive
from .pk2 import DEFAULT, DEFAULT_BASE_KEY, KeyMismatch, parse_hex_bytes

COLUMNS = {
    "label": ("Ad", 200, "w"),
    "item_type": ("Tür", 95, "center"),
    "race": ("Irk", 68, "center"),
    "degree": ("Derece", 62, "center"),
    "seal": ("Mühür", 68, "center"),
    "rate": ("Oran %", 84, "e"),
    "eff_share": ("Etkin pay", 86, "e"),
    "avg": ("Ort. kart", 86, "e"),
    "half": ("%50 kart", 82, "e"),
    "ninety": ("%90 kart", 82, "e"),
    "quantity": ("Adet", 54, "center"),
    "blue": ("Mavi özellik", 150, "w"),
    "active": ("Aktif", 58, "center"),
    "tree": ("UI Ağacı", 76, "center"),
    "code": ("Kod", 225, "w"),
    "item_id": ("Eşya ID", 76, "e"),
    "gacha_id": ("Gacha ID", 80, "e"),
    "level": ("Seviye", 64, "e"),
    "notice": ("Uyarı", 165, "w"),
    "extras": ("Ek oranlar (15–19)", 260, "w"),
}

THEMES = {
    "light": {
        "navy": "#0f2439",
        "ink": "#162b40",
        "slate": "#50667b",
        "teal": "#006e66",
        "teal_dark": "#065751",
        "pale": "#def3ec",
        "bg": "#eef3f7",
        "surface": "#ffffff",
        "card_bg": "#f3f8f9",
        "card_border": "#d6e6ea",
        "line": "#d3dde6",
        "amber": "#8c5115",
        "warn_bg": "#fff3d9",
        "odd": "#f6f9fb",
        "off": "#7b8996",
        "select_bg": "#c5e8e2",
        "select_fg": "#063b37",
        "heading_bg": "#e4ecf2",
        "heading_active": "#d4e2ea",
        "detail_bg": "#eaf3f5",
        "badge_fg": "#9be3d8",
        "kpi_bg": "#ffffff",
        "btn_bg": "#ffffff",
        "btn_fg": "#162b40",
        "diff_changed": "#fff3d9",
        "diff_only_a": "#fde8e8",
        "diff_only_b": "#e3f6ec",
    },
    "dark": {
        "navy": "#0b1622",
        "ink": "#e6edf3",
        "slate": "#94a7b8",
        "teal": "#22b8a6",
        "teal_dark": "#189687",
        "pale": "#173c3a",
        "bg": "#111a24",
        "surface": "#182330",
        "card_bg": "#1e2c3b",
        "card_border": "#2b3e52",
        "line": "#2c3d4f",
        "amber": "#f2b857",
        "warn_bg": "#362813",
        "odd": "#1c2938",
        "off": "#728496",
        "select_bg": "#1a4d48",
        "select_fg": "#e8fffa",
        "heading_bg": "#213142",
        "heading_active": "#2b4056",
        "detail_bg": "#1c2b3a",
        "badge_fg": "#7de3d6",
        "kpi_bg": "#182330",
        "btn_bg": "#223244",
        "btn_fg": "#e6edf3",
        "diff_changed": "#3a2e16",
        "diff_only_a": "#3d1e24",
        "diff_only_b": "#16382b",
    },
}

LANG_OPTIONS = (
    ("Otomatik (TR → EN)", "auto"),
    ("Türkçe", "tr"),
    ("İngilizce", "en"),
)


def cell(r: Reward, col: str, loss_total: int = 0):
    if col == "rate":
        return percentage(r.rate, r.rate_scale) + (" *" if r.uncertain else "")
    if col == "eff_share":
        if r.group == 2 and r.active and loss_total > 0:
            return "%" + decimal(r.rate * 100 / loss_total, 2)
        return "—"
    if col == "avg":
        val = average(r.rate, r.rate_scale)
        return decimal(val, 4) if val is not None else "çıkmaz"
    if col == "half":
        val = cards50(r.rate, r.rate_scale)
        return val if val is not None else "çıkmaz"
    if col == "ninety":
        val = cards90(r.rate, r.rate_scale)
        return val if val is not None else "çıkmaz"
    if col == "active":
        return "Evet" if r.active else "Hayır"
    if col == "tree":
        if r.tree_visible is True:
            return "Görünür"
        if r.tree_visible is False:
            return "Gizli"
        return "—"
    if col == "extras":
        return r.extra_rates_text or "—"
    value = getattr(r, col, "")
    if value == "" and col == "code":
        return MISSING
    return "—" if value in ("", None) else value


def sort_key(r: Reward, col: str):
    if col == "avg":
        value = average(r.rate, r.rate_scale)
    elif col == "half":
        value = cards50(r.rate, r.rate_scale)
    elif col == "ninety":
        value = cards90(r.rate, r.rate_scale)
    elif col == "eff_share":
        value = r.rate if r.active else -1
    elif col == "tree":
        value = 1 if r.tree_visible is True else (0 if r.tree_visible is False else -1)
    else:
        value = getattr(r, col, "")
    if isinstance(value, str):
        return plain(value)
    return math.inf if value is None else value


def filtered(
    rows: list[Reward],
    query: str,
    degree: str,
    item_type: str = "Tümü",
    seal: str = "Tümü",
    race: str = "Tümü",
    state: str = "Tümü",
) -> list[Reward]:
    terms = plain(query).split()
    out = []
    for r in rows:
        if degree != "Tümü":
            if degree == "Belirsiz":
                if r.degree is not None:
                    continue
            elif str(r.degree) != degree:
                continue
        if item_type != "Tümü" and r.item_type != item_type:
            continue
        if seal != "Tümü":
            if seal == "Mühürsüz":
                if r.seal:
                    continue
            elif r.seal != seal:
                continue
        if race != "Tümü" and r.race != race:
            continue
        if state == "Aktif" and not r.active:
            continue
        elif state == "Pasif" and r.active:
            continue
        elif state == "Ek oranlı" and not r.uncertain:
            continue
        elif state == "UI Gizli" and r.tree_visible is not False:
            continue
        if terms and not all(term in r.search for term in terms):
            continue
        out.append(r)
    return out


class KeyDialog(tk.Toplevel):
    """Modal dialog for custom PK2 Blowfish key and optional Base Key (XOR mask)."""

    def __init__(self, parent, reason: str, colors: dict[str, str], font_fn, px_fn):
        super().__init__(parent)
        self.title("Arşiv Anahtarı")
        self.configure(bg=colors["surface"])
        self.resizable(False, False)
        self.transient(parent)
        self.grab_set()
        self.result: tuple[str, bytes] | None = None

        p = px_fn
        body = tk.Frame(self, bg=colors["surface"])
        body.pack(fill="both", expand=True, padx=p(20), pady=p(16))

        tk.Label(
            body,
            text=reason,
            font=font_fn(13, True),
            bg=colors["surface"],
            fg=colors["amber"],
            wraplength=p(400),
            justify="left",
            anchor="w",
        ).pack(fill="x", pady=(0, p(8)))

        tk.Label(
            body,
            text="Bu sunucunun PK2 Blowfish anahtarını girin.\n"
            "Ham hex anahtar için hex:... veya maskesiz anahtar için raw:... öneki kullanılabilir.",
            font=font_fn(12),
            bg=colors["surface"],
            fg=colors["slate"],
            wraplength=p(400),
            justify="left",
            anchor="w",
        ).pack(fill="x", pady=(0, p(12)))

        tk.Label(body, text="Arşiv anahtarı", font=font_fn(12, True), bg=colors["surface"], fg=colors["ink"], anchor="w").pack(fill="x")
        self.key_var = tk.StringVar()
        key_entry = ttk.Entry(body, textvariable=self.key_var, show="*", width=44, font=font_fn(13))
        key_entry.pack(fill="x", pady=(p(3), p(10)))

        tk.Label(
            body,
            text="Özel taban maskesi / Base Key (hex, isteğe bağlı — boş bırakılırsa standart Joymax)",
            font=font_fn(11, True),
            bg=colors["surface"],
            fg=colors["slate"],
            anchor="w",
        ).pack(fill="x")
        self.base_var = tk.StringVar()
        ttk.Entry(body, textvariable=self.base_var, width=44, font=font_fn(12)).pack(fill="x", pady=(p(3), p(14)))

        self.err_var = tk.StringVar()
        tk.Label(body, textvariable=self.err_var, font=font_fn(11), bg=colors["surface"], fg=colors["amber"], anchor="w").pack(fill="x")

        btns = tk.Frame(body, bg=colors["surface"])
        btns.pack(fill="x", pady=(p(6), 0))
        tk.Button(
            btns,
            text="İptal",
            command=self.destroy,
            font=font_fn(12, True),
            bg=colors["btn_bg"],
            fg=colors["btn_fg"],
            relief="flat",
            bd=0,
            padx=p(14),
            pady=p(6),
            cursor="hand2",
        ).pack(side="right", padx=(p(8), 0))
        tk.Button(
            btns,
            text="Aç",
            command=self._submit,
            font=font_fn(12, True),
            bg=colors["teal"],
            fg="#ffffff",
            relief="flat",
            bd=0,
            padx=p(18),
            pady=p(6),
            cursor="hand2",
        ).pack(side="right")

        self.bind("<Return>", lambda _: self._submit())
        self.bind("<Escape>", lambda _: self.destroy())
        key_entry.focus_set()

    def _submit(self):
        key = self.key_var.get().strip()
        if not key:
            self.err_var.set("Anahtar boş olamaz.")
            return
        base_txt = self.base_var.get().strip()
        try:
            base_key = parse_hex_bytes(base_txt, "Taban maskesi") if base_txt else DEFAULT_BASE_KEY
        except KeyMismatch as exc:
            self.err_var.set(str(exc))
            return
        self.result = (key, base_key)
        self.destroy()


class App:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.theme_name = "light"
        self.c = THEMES[self.theme_name]
        root.title(f"{TITLE} v{VERSION}")
        root.configure(bg=self.c["bg"])
        self.scale = min(1.6, max(1.0, root.winfo_fpixels("1i") / 96))

        self.events: queue.Queue = queue.Queue()
        self.report: Report | None = None
        self.report_b: Report | None = None
        self.diff_report: DiffReport | None = None
        self.last_load_args: tuple[str, str, bytes] | None = None
        self.busy = False
        self.after_id = None
        self.group_rows: dict[int, list[Reward]] = {1: [], 2: [], 3: []}
        self.orders: dict[int, tuple[str | None, bool]] = {1: (None, False), 2: (None, False), 3: (None, False)}
        self.tables: dict[int, ttk.Treeview] = {}
        self.shown: dict[int, list[Reward]] = {}
        self.selected_reward: Reward | None = None
        self.generation = 0

        self.server = tk.StringVar()
        self.lang_label = tk.StringVar(value=LANG_OPTIONS[0][0])
        self.query = tk.StringVar()
        self.degree = tk.StringVar(value="Tümü")
        self.item_type = tk.StringVar(value="Tümü")
        self.seal_filter = tk.StringVar(value="Tümü")
        self.race_filter = tk.StringVar(value="Tümü")
        self.state_filter = tk.StringVar(value="Tümü")
        self.ov_type = tk.StringVar(value="Tümü")
        self.ov_race = tk.StringVar(value="Tümü")
        self.sim_cards = tk.StringVar(value="100")
        self.sim_result = tk.StringVar(value="")
        self.diff_filter = tk.StringVar(value="Oranı Değişen")
        self.diff_query = tk.StringVar()
        self.status = tk.StringVar(value="Başlamak için yerel Media.pk2 dosyanızı seçin.")
        self.count = tk.StringVar(value="")
        self.detail = tk.StringVar(value="")
        self.kpi_vars = [tk.StringVar(value="—") for _ in range(5)]

        self._themed_widgets: list[tuple[tk.Widget, str]] = []
        self.configure_style()

        sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
        width = min(self.px(1420), sw - self.px(36))
        height = min(self.px(880), sh - self.px(80))
        root.geometry(f"{width}x{height}+{max(0, (sw - width) // 2)}+{max(0, (sh - height) // 2 - 20)}")
        root.minsize(min(width, self.px(960)), min(height, self.px(640)))

        self.make_header()
        self.make_kpi_strip()
        self.make_footer()
        self.body = tk.Frame(root, bg=self.c["bg"])
        self.body.pack(fill="both", expand=True, padx=self.px(16), pady=(self.px(6), self.px(8)))
        self.make_tabs()
        self.make_overview()
        self.make_tables()
        self.make_compare_tab()
        self.make_diagnostics_tab()
        self.make_context_menu()
        self.tab_changed()

        self.sim_cards.trace_add("write", lambda *_: self._update_simulator())
        self.ov_type.trace_add("write", lambda *_: self._refresh_overview())
        self.ov_race.trace_add("write", lambda *_: self._refresh_overview())
        self.diff_filter.trace_add("write", lambda *_: self._render_diff())
        self.diff_query.trace_add("write", lambda *_: self._render_diff())

        root.bind("<Control-o>", lambda _: self.pick())
        root.bind("<Control-f>", lambda _: self.focus_search())
        root.bind("<Control-s>", lambda _: self.save())
        root.bind("<Control-S>", lambda _: self.save_json())
        root.bind("<Control-c>", lambda _: self._copy_selected_row())
        root.after(60, self.poll)

    def px(self, n: float) -> int:
        return round(n * self.scale)

    def font(self, size: int = 12, bold: bool = False):
        return ("Segoe UI", -self.px(size), "bold" if bold else "normal")

    def _lang_code(self) -> str:
        chosen = self.lang_label.get()
        for label, code in LANG_OPTIONS:
            if label == chosen:
                return code
        return "auto"

    def label(self, parent, text="", size=12, bold=False, fg=None, **kw):
        fg = fg or self.c["ink"]
        return tk.Label(
            parent,
            text=text,
            font=self.font(size, bold),
            bg=parent.cget("bg"),
            fg=fg,
            anchor="w",
            bd=0,
            **kw,
        )

    def button(self, parent, text, command, primary=False, subtle=False):
        if primary:
            bg, fg, abg, afg = self.c["teal"], "#ffffff", self.c["teal_dark"], "#ffffff"
        elif subtle:
            bg, fg, abg, afg = self.c["pale"], self.c["teal"], self.c["select_bg"], self.c["teal_dark"]
        else:
            bg, fg, abg, afg = self.c["btn_bg"], self.c["btn_fg"], self.c["pale"], self.c["teal"]
        return tk.Button(
            parent,
            text=text,
            command=command,
            font=self.font(12, True),
            bg=bg,
            fg=fg,
            relief="flat",
            bd=0,
            activebackground=abg,
            activeforeground=afg,
            cursor="hand2",
            padx=self.px(13),
            pady=self.px(7),
            highlightthickness=0,
        )

    def configure_style(self):
        c = self.c
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure(".", font=self.font(), background=c["bg"], foreground=c["ink"])
        style.configure(
            "Treeview",
            rowheight=self.px(27),
            font=self.font(12),
            background=c["surface"],
            fieldbackground=c["surface"],
            foreground=c["ink"],
            borderwidth=0,
            relief="flat",
        )
        style.configure("Summary.Treeview", rowheight=self.px(25))
        style.map(
            "Treeview",
            background=[("selected", c["select_bg"])],
            foreground=[("selected", c["select_fg"])],
        )
        style.configure(
            "Treeview.Heading",
            font=self.font(11, True),
            background=c["heading_bg"],
            foreground=c["ink"],
            padding=(self.px(4), self.px(7)),
            relief="flat",
            borderwidth=0,
        )
        style.map("Treeview.Heading", background=[("active", c["heading_active"])])
        style.configure(
            "TEntry",
            fieldbackground=c["surface"],
            foreground=c["ink"],
            bordercolor=c["line"],
            padding=self.px(5),
        )
        style.configure(
            "TCombobox",
            fieldbackground=c["surface"],
            background=c["surface"],
            foreground=c["ink"],
            arrowcolor=c["teal"],
            bordercolor=c["line"],
            padding=self.px(4),
        )
        style.map(
            "TCombobox",
            fieldbackground=[("readonly", c["surface"])],
            foreground=[("readonly", c["ink"])],
        )
        style.configure("TNotebook", tabmargins=0, borderwidth=0, background=c["bg"])
        style.configure(
            "TNotebook.Tab",
            font=self.font(13, True),
            foreground=c["slate"],
            padding=(self.px(16), self.px(8)),
            background=c["bg"],
            borderwidth=0,
        )
        style.map(
            "TNotebook.Tab",
            background=[("selected", c["surface"])],
            foreground=[("selected", c["teal"])],
        )
        style.configure(
            "Horizontal.TProgressbar",
            background=c["teal"],
            troughcolor=c["line"],
            borderwidth=0,
            thickness=self.px(3),
        )

    def toggle_theme(self):
        self.theme_name = "dark" if self.theme_name == "light" else "light"
        self.c = THEMES[self.theme_name]
        self._apply_theme()

    def _apply_theme(self):
        c = self.c
        self.configure_style()
        self.root.configure(bg=c["bg"])
        self.top_bar.configure(bg=c["navy"])
        self.badge_canvas.configure(bg=c["navy"])
        self.title_lbl.configure(bg=c["navy"], fg="#ffffff")
        self.ver_lbl.configure(bg=c["teal"], fg="#ffffff")
        self.offline_lbl.configure(bg=c["navy"], fg=c["badge_fg"])
        self.theme_btn.configure(
            text="Açık Tema" if self.theme_name == "dark" else "Koyu Tema",
            bg="#1d364f" if self.theme_name == "light" else "#23364a",
            fg="#ffffff",
        )
        self.action_bar.configure(bg=c["surface"])
        for child in self.action_bar.winfo_children():
            if isinstance(child, tk.Label):
                child.configure(bg=c["surface"], fg=c["slate"] if child is self.status_label else c["ink"])
        self.open_btn.configure(bg=c["teal"], fg="#ffffff", activebackground=c["teal_dark"])
        self.compare_btn.configure(bg=c["btn_bg"], fg=c["btn_fg"], activebackground=c["pale"])
        self.save_btn.configure(bg=c["pale"], fg=c["teal"], activebackground=c["select_bg"])
        self.json_btn.configure(bg=c["pale"], fg=c["teal"], activebackground=c["select_bg"])
        self.rail.configure(bg=c["line"])
        self.kpi_strip.configure(bg=c["bg"])
        for box, t_lbl, v_lbl in self.kpi_boxes:
            box.configure(bg=c["kpi_bg"], highlightbackground=c["line"])
            t_lbl.configure(bg=c["kpi_bg"], fg=c["slate"])
            v_lbl.configure(bg=c["kpi_bg"], fg=c["ink"])
        self.body.configure(bg=c["bg"])
        self.foot_bar.configure(bg=c["warn_bg"])
        self.foot_lbl.configure(bg=c["warn_bg"], fg=c["amber"])
        self.note_bar.configure(bg=c["bg"])
        self.note_lbl.configure(bg=c["bg"], fg=c["slate"])

        for page in self.pages.values():
            page.configure(bg=c["surface"])
            self._retheme_container(page, c["surface"])

        for tree in (*self.tables.values(), self.matrix, self.diff_tree, self.skip_tree):
            tree.tag_configure("odd", background=c["odd"])
            tree.tag_configure("off", foreground=c["off"])
            tree.tag_configure("extra", background=c["warn_bg"], foreground=c["amber"])
            tree.tag_configure("changed", background=c["diff_changed"])
            tree.tag_configure("only_a", background=c["diff_only_a"])
            tree.tag_configure("only_b", background=c["diff_only_b"])

        self.diag_text.configure(bg=c["card_bg"], fg=c["ink"], insertbackground=c["ink"])
        if self.report:
            self._refresh_overview()

    def _retheme_container(self, widget, bg):
        c = self.c
        for child in widget.winfo_children():
            if isinstance(child, tk.Frame):
                role = getattr(child, "_role", "")
                if role == "detail":
                    child.configure(bg=c["detail_bg"])
                    self._retheme_container(child, c["detail_bg"])
                elif role == "card":
                    child.configure(bg=c["card_bg"], highlightbackground=c["card_border"])
                    self._retheme_container(child, c["card_bg"])
                else:
                    child.configure(bg=bg)
                    self._retheme_container(child, bg)
            elif isinstance(child, tk.Label):
                role = getattr(child, "_role", "")
                fg = c["teal"] if role == "accent" else c["slate"] if role == "muted" else c["ink"]
                child.configure(bg=bg, fg=fg)
            elif isinstance(child, tk.Button):
                role = getattr(child, "_role", "")
                if role == "primary":
                    child.configure(bg=c["teal"], fg="#ffffff")
                else:
                    child.configure(bg=c["btn_bg"], fg=c["btn_fg"])

    def make_header(self):
        p = self.px
        self.top_bar = tk.Frame(self.root, bg=self.c["navy"])
        self.top_bar.pack(fill="x")

        self.badge_canvas = tk.Canvas(self.top_bar, width=p(36), height=p(36), bg=self.c["navy"], highlightthickness=0)
        self.badge_canvas.pack(side="left", padx=(p(16), p(10)), pady=p(10))
        self.badge_canvas.create_oval(p(2), p(2), p(34), p(34), outline="#74dcce", width=p(2))
        self.badge_canvas.create_polygon(
            *[p(x) for x in (18, 5, 22, 14, 31, 18, 22, 22, 18, 31, 14, 22, 5, 18, 14, 14)],
            fill="#ffd77a",
            outline="",
        )
        self.title_lbl = self.label(self.top_bar, TITLE, 19, True, "#ffffff")
        self.title_lbl.pack(side="left")

        self.ver_lbl = tk.Label(
            self.top_bar,
            text=f"v{VERSION}",
            font=self.font(10, True),
            bg=self.c["teal"],
            fg="#ffffff",
            padx=p(7),
            pady=p(2),
        )
        self.ver_lbl.pack(side="left", padx=(p(10), 0))

        self.theme_btn = tk.Button(
            self.top_bar,
            text="Koyu Tema",
            command=self.toggle_theme,
            font=self.font(11, True),
            bg="#1d364f",
            fg="#ffffff",
            relief="flat",
            bd=0,
            padx=p(11),
            pady=p(5),
            cursor="hand2",
        )
        self.theme_btn.pack(side="right", padx=(p(8), p(16)), pady=p(10))

        self.offline_lbl = self.label(self.top_bar, "●  Çevrimdışı  /  Salt okunur", 12, True, self.c["badge_fg"])
        self.offline_lbl.pack(side="right", padx=p(8))

        self.action_bar = tk.Frame(self.root, bg=self.c["surface"])
        self.action_bar.pack(fill="x")
        self.action_bar.columnconfigure(6, weight=1)

        self.open_btn = self.button(self.action_bar, "Media.pk2 seç", self.pick, primary=True)
        self.open_btn.grid(row=0, column=0, padx=(p(16), p(8)), pady=p(10))

        self.compare_btn = self.button(self.action_bar, "Karşılaştır", self.pick_compare)
        self.compare_btn.configure(state="disabled")
        self.compare_btn.grid(row=0, column=1, padx=(0, p(12)), pady=p(10))

        self.label(self.action_bar, "Sunucu", 12, True).grid(row=0, column=2, padx=(0, p(6)))
        ttk.Entry(self.action_bar, textvariable=self.server, width=14, font=self.font()).grid(
            row=0, column=3, padx=(0, p(12))
        )

        self.label(self.action_bar, "Dil", 12, True).grid(row=0, column=4, padx=(0, p(6)))
        lang_cb = ttk.Combobox(
            self.action_bar,
            textvariable=self.lang_label,
            values=[x[0] for x in LANG_OPTIONS],
            width=16,
            state="readonly",
            font=self.font(11),
        )
        lang_cb.grid(row=0, column=5, padx=(0, p(10)))
        lang_cb.bind("<<ComboboxSelected>>", lambda _: self._reload_language())

        self.status_label = self.label(self.action_bar, textvariable=self.status, fg=self.c["slate"])
        self.status_label.grid(row=0, column=6, sticky="ew", padx=p(10))
        self.status_label.bind("<Configure>", lambda ev: ev.widget.configure(wraplength=max(10, ev.width - 6)))

        self.save_btn = self.button(self.action_bar, "CSV kaydet", self.save, subtle=True)
        self.save_btn.configure(state="disabled")
        self.save_btn.grid(row=0, column=7, padx=(0, p(6)))

        self.json_btn = self.button(self.action_bar, "JSON kaydet", self.save_json, subtle=True)
        self.json_btn.configure(state="disabled")
        self.json_btn.grid(row=0, column=8, padx=(0, p(16)))

        self.rail = tk.Frame(self.root, bg=self.c["line"], height=p(3))
        self.rail.pack(fill="x")
        self.progress = ttk.Progressbar(self.rail, mode="determinate")
        self.progress.place(x=0, y=0, relwidth=1, relheight=1)

    def make_kpi_strip(self):
        p = self.px
        self.kpi_strip = tk.Frame(self.root, bg=self.c["bg"])
        self.kpi_strip.pack(fill="x", padx=p(16), pady=(p(8), 0))
        titles = ("Toplam Satır", "Aktif Kazanma", "Kaybetme Toplamı", "Özel / Etkinlik", "Durum / Tanı")
        self.kpi_boxes = []
        for i, title in enumerate(titles):
            self.kpi_strip.columnconfigure(i, weight=1, uniform="kpi")
            box = tk.Frame(
                self.kpi_strip,
                bg=self.c["kpi_bg"],
                highlightbackground=self.c["line"],
                highlightthickness=1,
            )
            box.grid(row=0, column=i, padx=(0 if i == 0 else p(6), 0), sticky="nsew")
            t_lbl = self.label(box, title, 10, True, self.c["slate"])
            t_lbl.pack(fill="x", padx=p(10), pady=(p(6), 0))
            v_lbl = self.label(box, textvariable=self.kpi_vars[i], size=13, bold=True, fg=self.c["ink"])
            v_lbl.pack(fill="x", padx=p(10), pady=(p(1), p(6)))
            self.kpi_boxes.append((box, t_lbl, v_lbl))

    def make_footer(self):
        p = self.px
        self.foot_bar = tk.Frame(self.root, bg=self.c["warn_bg"])
        self.foot_bar.pack(side="bottom", fill="x")
        self.foot_lbl = self.label(self.foot_bar, WARNING, 12, True, self.c["amber"], wraplength=p(960), justify="left")
        self.foot_lbl.pack(side="left", padx=p(16), pady=p(8))

        self.note_bar = tk.Frame(self.root, bg=self.c["bg"])
        self.note_bar.pack(side="bottom", fill="x", padx=p(16), pady=(0, p(5)))
        self.note_lbl = self.label(self.note_bar, NOTE, 11, fg=self.c["slate"], wraplength=p(900), justify="left")
        self.note_lbl.pack(side="left", fill="x", expand=True)

    def make_tabs(self):
        self.tabs = ttk.Notebook(self.body)
        self.tabs.pack(fill="both", expand=True)
        self.pages: dict[str, tk.Frame] = {}
        for key, title in (
            ("overview", "Özet"),
            ("win", "Kazanma"),
            ("loss", "Kaybetme"),
            ("extra", "Diğer Setler"),
            ("compare", "Karşılaştırma"),
            ("diag", "Okuma Raporu"),
        ):
            page = tk.Frame(self.tabs, bg=self.c["surface"])
            self.pages[key] = page
            self.tabs.add(page, text=title)
        # Hide extra-sets tab unless a PK2 actually contains Set 3+
        self.tabs.hide(self.pages["extra"])
        self.tabs.bind("<<NotebookTabChanged>>", self.tab_changed)

    def make_tree(self, parent, columns, height):
        wrap = tk.Frame(parent, bg=self.c["surface"])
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
        tree.tag_configure("odd", background=self.c["odd"])
        tree.tag_configure("off", foreground=self.c["off"])
        tree.tag_configure("extra", background=self.c["warn_bg"], foreground=self.c["amber"])
        tree.tag_configure("changed", background=self.c["diff_changed"])
        tree.tag_configure("only_a", background=self.c["diff_only_a"])
        tree.tag_configure("only_b", background=self.c["diff_only_b"])
        return tree

    def make_overview(self):
        p = self.px
        page = self.pages["overview"]
        top = tk.Frame(page, bg=self.c["surface"])
        top.pack(fill="x", padx=p(14), pady=(p(12), p(4)))
        self.label(top, "Özel Ödül Özeti", 16, True).pack(side="left")
        self.totals = self.label(top, "", 12, True, self.c["teal"])
        self.totals._role = "accent"
        self.totals.pack(side="right")

        self.cards = tk.Frame(page, bg=self.c["surface"])
        self.cards.pack(fill="x", padx=p(10), pady=p(4))

        bar = tk.Frame(page, bg=self.c["surface"])
        bar.pack(fill="x", padx=p(14), pady=(p(8), p(4)))
        self.description = self.label(
            bar,
            "Dosya seçildiğinde özel ödüller ve derece aralıkları burada görünür.",
            12,
            fg=self.c["slate"],
        )
        self.description._role = "muted"
        self.description.pack(side="left", fill="x", expand=True)

        self.label(bar, "Eşya Türü", 11, True).pack(side="left", padx=(p(10), p(4)))
        ttk.Combobox(
            bar,
            textvariable=self.ov_type,
            values=("Tümü", "Silah", "Kalkan", "Zırh", "Takı", "Simya Taşı"),
            width=11,
            state="readonly",
            font=self.font(11),
        ).pack(side="left", padx=(0, p(10)))

        self.label(bar, "Irk", 11, True).pack(side="left", padx=(0, p(4)))
        ttk.Combobox(
            bar,
            textvariable=self.ov_race,
            values=("Tümü", "Çin", "Avrupa"),
            width=9,
            state="readonly",
            font=self.font(11),
        ).pack(side="left")

        box = tk.Frame(page, bg=self.c["surface"])
        box.pack(fill="both", expand=True, padx=p(14), pady=(0, p(10)))
        headers = ("Derece", *SERIES)
        self.matrix = self.make_tree(box, headers, 8)
        self.matrix.configure(style="Summary.Treeview")
        for col in headers:
            self.matrix.heading(col, text=col)
            self.matrix.column(col, width=p(116), minwidth=p(100), stretch=True, anchor="center")
        self.matrix.bind("<Double-1>", self.open_degree)
        self.matrix.bind("<Return>", self.open_degree)
        self.draw_cards([(key, "—") for key in CATEGORIES])

    def draw_cards(self, cards: list[tuple[str, str]]):
        for child in self.cards.winfo_children():
            child.destroy()
        per_line = 6 if len(cards) <= 6 else 5 if len(cards) <= 10 else 6
        for i in range(6):
            self.cards.columnconfigure(i, weight=1 if i < per_line else 0, uniform="card" if i < per_line else "")
        for i, (name, rate) in enumerate(cards):
            block = tk.Frame(
                self.cards,
                bg=self.c["card_bg"],
                highlightbackground=self.c["card_border"],
                highlightthickness=1,
                cursor="hand2",
            )
            block._role = "card"
            block.grid(row=i // per_line, column=i % per_line, padx=self.px(4), pady=self.px(3), sticky="nsew")
            lbl_name = self.label(block, name, 11, True, self.c["slate"], wraplength=self.px(160), justify="left")
            lbl_name._role = "muted"
            lbl_name.pack(fill="x", padx=self.px(9), pady=(self.px(7), 0))
            no_data = rate in ("—", EMPTY, MISSING, "yalnız pasif")
            lbl_rate = self.label(
                block,
                rate,
                12 if no_data else 15,
                True,
                self.c["slate"] if no_data else self.c["teal"],
                wraplength=self.px(160),
                justify="left",
            )
            lbl_rate._role = "muted" if no_data else "accent"
            lbl_rate.pack(fill="x", padx=self.px(9), pady=(self.px(2), self.px(7)))
            for w in (block, lbl_name, lbl_rate):
                w.bind("<Button-1>", lambda _, cat=name: self.open_category(cat))

    def make_tables(self):
        p = self.px
        self.combos_deg = []
        self.combos_type = []
        self.search_boxes = {}
        page_keys = {1: "win", 2: "loss", 3: "extra"}
        for group in (1, 2, 3):
            page = self.pages[page_keys[group]]
            bar = tk.Frame(page, bg=self.c["surface"])
            bar.pack(fill="x", padx=p(14), pady=(p(10), p(8)))

            self.label(bar, "Ara", 11, True).pack(side="left")
            search = ttk.Entry(bar, textvariable=self.query, font=self.font(11), width=20)
            search.pack(side="left", padx=(p(5), p(10)))
            self.search_boxes[group] = search

            self.label(bar, "Derece", 11, True).pack(side="left")
            cb_deg = ttk.Combobox(bar, textvariable=self.degree, values=("Tümü",), width=8, state="readonly", font=self.font(11))
            cb_deg.pack(side="left", padx=(p(4), p(8)))
            self.combos_deg.append(cb_deg)

            self.label(bar, "Tür", 11, True).pack(side="left")
            cb_type = ttk.Combobox(bar, textvariable=self.item_type, values=("Tümü",), width=12, state="readonly", font=self.font(11))
            cb_type.pack(side="left", padx=(p(4), p(8)))
            self.combos_type.append(cb_type)

            self.label(bar, "Mühür", 11, True).pack(side="left")
            ttk.Combobox(
                bar,
                textvariable=self.seal_filter,
                values=("Tümü", "Star", "Moon", "Sun", "Nova", "SOX", "Mühürsüz"),
                width=9,
                state="readonly",
                font=self.font(11),
            ).pack(side="left", padx=(p(4), p(8)))

            self.label(bar, "Irk", 11, True).pack(side="left")
            ttk.Combobox(
                bar,
                textvariable=self.race_filter,
                values=("Tümü", "Çin", "Avrupa", "Ortak"),
                width=8,
                state="readonly",
                font=self.font(11),
            ).pack(side="left", padx=(p(4), p(8)))

            self.label(bar, "Durum", 11, True).pack(side="left")
            ttk.Combobox(
                bar,
                textvariable=self.state_filter,
                values=("Tümü", "Aktif", "Pasif", "Ek oranlı", "UI Gizli"),
                width=10,
                state="readonly",
                font=self.font(11),
            ).pack(side="left", padx=(p(4), p(8)))

            self.button(bar, "Temizle", self.clear_filter).pack(side="left", padx=(0, p(6)))
            cnt_lbl = self.label(bar, textvariable=self.count, size=11, fg=self.c["slate"])
            cnt_lbl._role = "muted"
            cnt_lbl.pack(side="right")

            if group == 2:
                self.loss_label = self.label(page, "", 12, True, self.c["teal"])
                self.loss_label._role = "accent"
                self.loss_label.pack(fill="x", padx=p(14), pady=(0, p(6)))

            # Bottom detail + interactive card simulator bar
            details = tk.Frame(page, bg=self.c["detail_bg"])
            details._role = "detail"
            details.pack(side="bottom", fill="x", padx=p(14), pady=(p(6), p(10)))
            self.label(details, textvariable=self.detail, fg=self.c["ink"], size=11, justify="left", wraplength=p(760)).pack(
                side="left", fill="x", expand=True, padx=p(10), pady=p(7)
            )
            if group == 1:
                sim_box = tk.Frame(details, bg=self.c["detail_bg"])
                sim_box._role = "detail"
                sim_box.pack(side="right", padx=p(10), pady=p(5))
                self.label(sim_box, "Kart Simülatörü:", 11, True, self.c["teal"]).pack(side="left", padx=(0, p(4)))
                ttk.Entry(sim_box, textvariable=self.sim_cards, width=6, font=self.font(11)).pack(side="left", padx=(0, p(4)))
                self.label(sim_box, "kart →", 11, fg=self.c["slate"]).pack(side="left", padx=(0, p(4)))
                sim_lbl = self.label(sim_box, textvariable=self.sim_result, size=12, bold=True, fg=self.c["teal"])
                sim_lbl._role = "accent"
                sim_lbl.pack(side="left")

            box = tk.Frame(page, bg=self.c["surface"])
            box.pack(fill="both", expand=True, padx=p(14))
            if group == 1:
                columns = [c for c in COLUMNS if c != "eff_share"]
            elif group == 2:
                columns = [c for c in COLUMNS if c not in ("avg", "half", "ninety", "tree")]
            else:
                columns = [c for c in COLUMNS if c != "eff_share"]

            tree = self.make_tree(box, columns, 8)
            self.tables[group] = tree
            for col in columns:
                label, size, align = COLUMNS[col]
                tree.heading(col, text=label, command=lambda c=col, g=group: self.sort(g, c))
                tree.column(col, width=p(size), minwidth=p(42), stretch=col in ("label", "code"), anchor=align)
            tree.bind("<<TreeviewSelect>>", lambda _, g=group: self.show_row(g))
            tree.bind("<Double-1>", lambda _, g=group: self.show_row(g, True))
            tree.bind("<Return>", lambda _, g=group: self.show_row(g, True))
            tree.bind("<Button-3>", lambda ev, g=group: self._popup_menu(ev, g))

        for var in (self.query, self.degree, self.item_type, self.seal_filter, self.race_filter, self.state_filter):
            var.trace_add("write", self.schedule)

    def make_compare_tab(self):
        p = self.px
        page = self.pages["compare"]
        bar = tk.Frame(page, bg=self.c["surface"])
        bar.pack(fill="x", padx=p(14), pady=p(10))

        self.cmp_pick_btn = self.button(bar, "2. Media.pk2 seç", self.pick_compare, primary=True)
        self.cmp_pick_btn._role = "primary"
        self.cmp_pick_btn.pack(side="left", padx=(0, p(10)))

        self.label(bar, "Filtre", 11, True).pack(side="left")
        ttk.Combobox(
            bar,
            textvariable=self.diff_filter,
            values=("Tümü", "Oranı Değişen", "Sadece A", "Sadece B", "Aynı"),
            width=14,
            state="readonly",
            font=self.font(11),
        ).pack(side="left", padx=(p(4), p(10)))

        self.label(bar, "Ara", 11, True).pack(side="left")
        ttk.Entry(bar, textvariable=self.diff_query, width=20, font=self.font(11)).pack(side="left", padx=(p(4), p(10)))

        self.diff_csv_btn = self.button(bar, "Farkları CSV kaydet", self.save_diff_csv)
        self.diff_csv_btn.configure(state="disabled")
        self.diff_csv_btn.pack(side="right")

        self.diff_summary = self.label(
            page,
            "Önce bir Media.pk2 açın, ardından karşılaştırmak için ikinci bir Media.pk2 seçin.",
            12,
            True,
            self.c["slate"],
        )
        self.diff_summary._role = "muted"
        self.diff_summary.pack(fill="x", padx=p(14), pady=(0, p(6)))

        box = tk.Frame(page, bg=self.c["surface"])
        box.pack(fill="both", expand=True, padx=p(14), pady=(0, p(10)))
        cols = ("status", "set", "name", "code", "type", "degree", "seal", "blue", "rate_a", "rate_b", "delta")
        widths = {
            "status": ("Durum", 90, "center"),
            "set": ("Set", 78, "center"),
            "name": ("Ad", 180, "w"),
            "code": ("Kod", 210, "w"),
            "type": ("Tür", 90, "center"),
            "degree": ("Derece", 60, "center"),
            "seal": ("Mühür", 65, "center"),
            "blue": ("Mavi", 120, "w"),
            "rate_a": ("Oran A", 85, "e"),
            "rate_b": ("Oran B", 85, "e"),
            "delta": ("Fark", 130, "e"),
        }
        self.diff_tree = self.make_tree(box, cols, 10)
        for col in cols:
            lbl, w, align = widths[col]
            self.diff_tree.heading(col, text=lbl)
            self.diff_tree.column(col, width=p(w), minwidth=p(45), stretch=col in ("name", "code"), anchor=align)

    def make_diagnostics_tab(self):
        p = self.px
        page = self.pages["diag"]
        top = tk.Frame(page, bg=self.c["surface"])
        top.pack(fill="x", padx=p(14), pady=(p(10), p(6)))
        self.label(top, "Okuma Raporu ve PK2 Tanı Bilgileri", 15, True).pack(side="left")
        self.copy_diag_btn = self.button(top, "Raporu Kopyala", self._copy_diagnostics)
        self.copy_diag_btn.configure(state="disabled")
        self.copy_diag_btn.pack(side="right")

        self.diag_text = tk.Text(
            page,
            height=11,
            font=("Consolas", -p(11)),
            bg=self.c["card_bg"],
            fg=self.c["ink"],
            relief="flat",
            bd=0,
            padx=p(10),
            pady=p(8),
            wrap="word",
        )
        self.diag_text.pack(fill="x", padx=p(14), pady=(0, p(8)))
        self.diag_text.configure(state="disabled")

        self.label(page, "Atlanan Satır Örnekleri (İlk 50)", 12, True).pack(fill="x", padx=p(14), pady=(0, p(4)))
        box = tk.Frame(page, bg=self.c["surface"])
        box.pack(fill="both", expand=True, padx=p(14), pady=(0, p(10)))
        cols = ("file", "line", "reason", "preview")
        self.skip_tree = self.make_tree(box, cols, 6)
        for col, lbl, w, align in (
            ("file", "Dosya", 160, "w"),
            ("line", "Satır", 65, "e"),
            ("reason", "Neden", 220, "w"),
            ("preview", "Ham İçerik", 480, "w"),
        ):
            self.skip_tree.heading(col, text=lbl)
            self.skip_tree.column(col, width=p(w), minwidth=p(50), stretch=col == "preview", anchor=align)

    def make_context_menu(self):
        self.ctx_menu = tk.Menu(self.root, tearoff=0)
        self.ctx_menu.add_command(label="Eşya kodunu kopyala", command=self._copy_selected_code)
        self.ctx_menu.add_command(label="Satırı panoya kopyala", command=self._copy_selected_row)
        self.ctx_menu.add_separator()
        self.ctx_menu.add_command(label="Ayrıntıları göster", command=self._popup_selected_detail)

    def _active_group(self) -> int | None:
        tab_id = self.tabs.select()
        if not tab_id:
            return None
        widget = self.root.nametowidget(tab_id)
        for g, key in ((1, "win"), (2, "loss"), (3, "extra")):
            if widget is self.pages[key]:
                return g
        return None

    def _popup_menu(self, event, group: int):
        tree = self.tables[group]
        row_id = tree.identify_row(event.y)
        if row_id:
            tree.selection_set(row_id)
            self.show_row(group)
            self.ctx_menu.tk_popup(event.x_root, event.y_root)

    def _copy_selected_code(self):
        if self.selected_reward and self.selected_reward.code:
            self.root.clipboard_clear()
            self.root.clipboard_append(self.selected_reward.code)
            self.status.set(f"Kopyalandı: {self.selected_reward.code}")

    def _copy_selected_row(self):
        if self.selected_reward:
            self.root.clipboard_clear()
            self.root.clipboard_append(reward_to_tsv(self.selected_reward))
            self.status.set(f"Satır panoya kopyalandı: {self.selected_reward.label}")

    def _popup_selected_detail(self):
        g = self._active_group()
        if g:
            self.show_row(g, popup=True)

    def _copy_diagnostics(self):
        txt = self.diag_text.get("1.0", "end").strip()
        if txt:
            self.root.clipboard_clear()
            self.root.clipboard_append(txt)
            self.status.set("Okuma raporu panoya kopyalandı.")

    def focus_search(self):
        group = self._active_group() or 1
        self.tabs.select(self.pages["win" if group == 1 else "loss" if group == 2 else "extra"])
        self.search_boxes[group].focus_set()
        self.search_boxes[group].selection_range(0, "end")

    def open_degree(self, _event=None):
        selection = self.matrix.selection()
        if not selection:
            return
        text = self.matrix.set(selection[0], "Derece")
        self.clear_filter()
        self.degree.set(text.split(".")[0] if text != MISSING else "Belirsiz")
        self.tabs.select(self.pages["win"])

    def open_category(self, category: str):
        if not self.report:
            return
        self.clear_filter()
        self.query.set(category)
        self.tabs.select(self.pages["win"])

    def clear_filter(self):
        self.query.set("")
        self.degree.set("Tümü")
        self.item_type.set("Tümü")
        self.seal_filter.set("Tümü")
        self.race_filter.set("Tümü")
        self.state_filter.set("Tümü")

    def tab_changed(self, *_):
        self.schedule()

    def schedule(self, *_):
        self.generation += 1
        if self.after_id is not None:
            self.root.after_cancel(self.after_id)
        self.after_id = self.root.after(100, self.render_table)

    def sort(self, group: int, col: str):
        old, descending = self.orders[group]
        self.orders[group] = (col, not descending if old == col else False)
        self.schedule()

    def render_table(self):
        self.after_id = None
        group = self._active_group()
        if group is None:
            return
        current = self.generation
        tree = self.tables[group]
        children = tree.get_children()
        if children:
            tree.delete(*children)
        rows = filtered(
            self.group_rows[group],
            self.query.get(),
            self.degree.get(),
            self.item_type.get(),
            self.seal_filter.get(),
            self.race_filter.get(),
            self.state_filter.get(),
        )
        column, reverse = self.orders[group]
        if column:
            rows.sort(key=lambda r: sort_key(r, column), reverse=reverse)

        all_cols = list(tree["columns"])
        has_extras = any(r.extra for r in self.group_rows[group])
        has_tree = bool(self.report and self.report.diagnostics.has_gacha_tree)
        disp = [
            c
            for c in all_cols
            if (has_extras or c not in ("notice", "extras")) and (has_tree or c != "tree")
        ]
        if has_extras and "notice" in disp and "extras" in disp:
            disp = [c for c in disp if c not in ("notice", "extras")]
            insert_at = min(6, len(disp))
            disp[insert_at:insert_at] = ["notice", "extras"]
        tree.configure(displaycolumns=disp)
        for col in disp:
            suffix = ("  ▼" if reverse else "  ▲") if column == col else ""
            tree.heading(col, text=COLUMNS[col][0] + suffix)

        self.shown[group] = rows
        self.count.set(f"{len(rows)} / {len(self.group_rows[group])} satır")
        self.detail.set(
            "Satır seçerek ayrıntıları ve kart simülasyonunu görün.  •  Sağ tıkla kopyala  •  Sütun başlığına tıkla sırala."
            if rows
            else "Eşleşen ödül bulunamadı."
        )
        self.selected_reward = None
        self.sim_result.set("")

        loss_total = self.report.loss_total if self.report else 0
        if group == 2 and self.report:
            visible = sum(r.rate for r in rows if r.active)
            pct = decimal(visible * 100 / self.report.rate_scale, 2)
            note = "" if len(rows) == len(self.group_rows[group]) else f"     Filtrede  %{pct}"
            self.loss_label.configure(
                text=self.report.loss_text() + note,
                fg=self.c["teal"] if loss_total == self.report.rate_scale else self.c["amber"],
            )

        def insert_batch(start: int):
            if current != self.generation:
                return
            end = min(start + 140, len(rows))
            for i in range(start, end):
                r = rows[i]
                tags = ("extra",) if r.uncertain else ("off",) if not r.active else ("odd",) if i % 2 else ()
                tree.insert("", "end", iid=str(i), values=[cell(r, c, loss_total) for c in all_cols], tags=tags)
            if end < len(rows):
                self.root.after(1, insert_batch, end)

        insert_batch(0)

    def _update_simulator(self):
        r = self.selected_reward
        if not r or r.group != 1:
            self.sim_result.set("")
            return
        raw = self.sim_cards.get().strip()
        if not raw.isdecimal() or int(raw) <= 0:
            self.sim_result.set("Geçersiz sayı")
            return
        n = min(10_000_000, int(raw))
        prob = prob_after_cards(r.rate, n, r.rate_scale) * 100
        self.sim_result.set(f"%{decimal(prob, 2)} en az 1 kez")

    def show_row(self, group: int, popup: bool = False):
        sel = self.tables[group].selection()
        if not sel or group != self._active_group():
            return
        rows = self.shown.get(group, [])
        idx = int(sel[0])
        if idx >= len(rows):
            return
        r = rows[idx]
        self.selected_reward = r
        self._update_simulator()
        loss_total = self.report.loss_total if self.report else 0

        fields = [
            f"{r.code or MISSING}   •   Eşya ID {r.item_id}   •   Gacha ID {r.gacha_id}   •   {r.item_type or '—'} ({r.race or '—'})",
            f"Ad: {r.name}   •   Ham oran: {r.rate} / {r.rate_scale} ({percentage(r.rate, r.rate_scale)})   •   Seviye: {cell(r, 'level')}",
        ]
        if r.extra:
            fields.append(f"Ek sütunlar: {r.extra_rates_text}  ({r.extras})")
        if r.notice:
            fields.append(f"Not: {r.notice}")
        self.detail.set("\n".join(fields)[:420])

        if popup:
            extra_lines = [
                f"Set: {r.group}   •   Adet: {r.quantity}   •   Aktif: {cell(r, 'active')}",
                f"Mavi özellik: {cell(r, 'blue')}   (Ham: {r.raw_blue or '—'})",
            ]
            if r.group == 1:
                extra_lines.append(
                    f"Ort. kart: {cell(r, 'avg')}   •   %50 için: {cell(r, 'half')}   •   %90 için: {cell(r, 'ninety')}"
                )
            elif r.group == 2:
                extra_lines.append(f"Kaybetme seti etkin payı: {cell(r, 'eff_share', loss_total)}")
            if r.description:
                extra_lines.append(f"Açıklama: {r.description[:300]}")
            messagebox.showinfo("Ödül Ayrıntısı", "\n\n".join(fields + extra_lines), parent=self.root)

    def pick(self):
        if self.busy:
            return
        path = filedialog.askopenfilename(
            parent=self.root,
            title="Media.pk2 seç",
            filetypes=[("PK2 arşivi", "*.pk2"), ("Tüm dosyalar", "*.*")],
        )
        if path:
            self.start(path)

    def pick_compare(self):
        if self.busy or not self.report:
            return
        path = filedialog.askopenfilename(
            parent=self.root,
            title="Karşılaştırılacak 2. Media.pk2 dosyasını seç",
            filetypes=[("PK2 arşivi", "*.pk2"), ("Tüm dosyalar", "*.*")],
        )
        if path:
            self._start_compare(path)

    def _reload_language(self):
        if self.busy or not self.last_load_args:
            return
        path, key, base_key = self.last_load_args
        self.start(path, key=key, base_key=base_key)

    def start(self, path: str, key: str = DEFAULT, base_key: bytes = DEFAULT_BASE_KEY):
        if self.busy:
            return
        self.busy = True
        self.report = None
        self.diff_report = None
        self.last_load_args = (path, key, base_key)
        self.generation += 1
        self.clear_filter()
        self.tabs.select(self.pages["overview"])
        self.draw_cards([(k, "—") for k in CATEGORIES])
        self.description.configure(text="Ödüller, eşya kodları ve adlar eşleştiriliyor…")
        self.totals.configure(text="")
        self.loss_label.configure(text="")
        self.detail.set("")
        self.count.set("")
        self.sim_result.set("")
        self.shown.clear()
        for v in self.kpi_vars:
            v.set("…")
        for g, tree in self.tables.items():
            self.group_rows[g] = []
            self.orders[g] = (None, False)
            tree.delete(*tree.get_children())
        self.matrix.delete(*self.matrix.get_children())
        self.diff_tree.delete(*self.diff_tree.get_children())
        self.skip_tree.delete(*self.skip_tree.get_children())
        self.status_label.configure(fg=self.c["slate"])
        self.status.set("Dosya açılıyor…")
        for btn in (self.open_btn, self.compare_btn, self.save_btn, self.json_btn, self.diff_csv_btn, self.copy_diag_btn):
            btn.configure(state="disabled")
        self.progress.configure(mode="indeterminate")
        self.progress.start(12)

        lang = self._lang_code()

        def worker():
            try:
                report = read_archive(
                    path,
                    key=key,
                    progress=lambda s: self.events.put(("status", s)),
                    base_key=base_key,
                    lang=lang,
                )
            except KeyMismatch as exc:
                self.events.put(("key", ("primary", path, str(exc))))
            except (OSError, ValueError) as exc:
                self.events.put(
                    (
                        "error",
                        str(exc)
                        if isinstance(exc, ValueError)
                        else "Dosya okunamadı. Konumu ve okuma iznini kontrol edin.",
                    )
                )
            except Exception as exc:
                self.events.put(("error", f"Dosya okunamadı ({type(exc).__name__})."))
            else:
                self.events.put(("done", report))

        threading.Thread(target=worker, name="PK2-reader", daemon=True).start()

    def _start_compare(self, path_b: str, key: str = DEFAULT, base_key: bytes = DEFAULT_BASE_KEY):
        if self.busy or not self.report:
            return
        self.busy = True
        self.status.set("2. PK2 karşılaştırma için okunuyor…")
        self.progress.configure(mode="indeterminate")
        self.progress.start(12)
        lang = self._lang_code()
        report_a = self.report

        def worker():
            try:
                rep_b = read_archive(
                    path_b,
                    key=key,
                    progress=lambda s: self.events.put(("status", f"[2. PK2] {s}")),
                    base_key=base_key,
                    lang=lang,
                )
                diff = compare_reports(report_a, rep_b)
            except KeyMismatch as exc:
                self.events.put(("key", ("compare", path_b, str(exc))))
            except (OSError, ValueError) as exc:
                self.events.put(("error", str(exc)))
            except Exception as exc:
                self.events.put(("error", f"Karşılaştırma başarısız ({type(exc).__name__})."))
            else:
                self.events.put(("compare_done", (rep_b, diff)))

        threading.Thread(target=worker, name="PK2-compare", daemon=True).start()

    def poll(self):
        try:
            while True:
                event, payload = self.events.get_nowait()
                if event == "status":
                    self.status.set(payload)
                    continue
                self.busy = False
                self.progress.stop()
                self.progress.configure(mode="determinate", value=100 if event in ("done", "compare_done") else 0)
                self.open_btn.configure(state="normal")
                if event == "done":
                    self.present(payload)
                elif event == "compare_done":
                    self.report_b, self.diff_report = payload
                    self.compare_btn.configure(state="normal")
                    self.diff_csv_btn.configure(state="normal")
                    self._render_diff()
                    self.tabs.select(self.pages["compare"])
                    self.status.set(
                        f"Karşılaştırma hazır · Değişen: {self.diff_report.changed} · "
                        f"Sadece A: {self.diff_report.only_a} · Sadece B: {self.diff_report.only_b}"
                    )
                elif event == "key":
                    mode, path, reason = payload
                    self.status.set(reason)
                    dlg = KeyDialog(self.root, reason, self.c, self.font, self.px)
                    self.root.wait_window(dlg)
                    if dlg.result:
                        k, bk = dlg.result
                        if mode == "compare":
                            self._start_compare(path, key=k, base_key=bk)
                        else:
                            self.start(path, key=k, base_key=bk)
                    else:
                        self.description.configure(text="Anahtar girilmedi. Okuma iptal edildi.")
                else:
                    self.status.set(payload)
                    self.status_label.configure(fg=self.c["amber"])
                    if not self.report:
                        self.description.configure(text="Ödüller bulunamadı.")
                    messagebox.showerror(TITLE, payload, parent=self.root)
        except queue.Empty:
            pass
        finally:
            self.root.after(60, self.poll)

    def _refresh_overview(self):
        if not self.report:
            return
        self.matrix.delete(*self.matrix.get_children())
        cards, matrix = overview(
            self.report,
            item_type_filter=self.ov_type.get(),
            race_filter=self.ov_race.get(),
        )
        self.draw_cards(cards)
        for i, line in enumerate(matrix):
            self.matrix.insert("", "end", values=line, tags=("odd",) if i % 2 else ())

    def present(self, report: Report):
        self.report = report
        self.group_rows[1] = [r for r in report.rows if r.group == 1]
        self.group_rows[2] = [r for r in report.rows if r.group == 2]
        self.group_rows[3] = [r for r in report.rows if r.group > 2]

        self.tabs.tab(self.pages["win"], text=f"Kazanma  {len(self.group_rows[1])}")
        self.tabs.tab(self.pages["loss"], text=f"Kaybetme  {len(self.group_rows[2])}")
        if self.group_rows[3]:
            self.tabs.add(self.pages["extra"], text=f"Diğer Setler  {len(self.group_rows[3])}")
        else:
            self.tabs.hide(self.pages["extra"])

        # Populate KPIs
        win_active = sum(r.active for r in self.group_rows[1])
        special_cnt = sum(1 for r in self.group_rows[1] if r.category and r.category not in ("Luck taşı", "Steady taşı"))
        loss_pct = (
            f"%{decimal(report.loss_total * 100 / report.rate_scale, 1)}"
            if self.group_rows[2]
            else "Yok"
        )
        self.kpi_vars[0].set(f"{len(report.rows)}  ({report.skipped} atlandı)")
        self.kpi_vars[1].set(f"{win_active} / {len(self.group_rows[1])}")
        self.kpi_vars[2].set(f"{loss_pct} ({report.loss_total}/{report.rate_scale})" if self.group_rows[2] else "Yok")
        self.kpi_vars[3].set(f"{special_cnt} özel ödül")
        self.kpi_vars[4].set(f"{len(report.warnings)} uyarı" if report.warnings else "Sorunsuz ✓")

        nums = sorted({r.degree for r in report.rows if r.degree is not None})
        deg_opts = ["Tümü", *map(str, nums)]
        if any(r.degree is None for r in report.rows):
            deg_opts.append("Belirsiz")
        for cb in self.combos_deg:
            cb.configure(values=deg_opts)

        types = sorted({r.item_type for r in report.rows if r.item_type})
        type_opts = ["Tümü", *types]
        for cb in self.combos_type:
            cb.configure(values=type_opts)

        self._refresh_overview()
        self.totals.configure(
            text=report.loss_text(),
            fg=self.c["teal"] if report.loss_total == report.rate_scale else self.c["amber"],
        )
        unknown = sum(r.uncertain for r in report.rows)
        desc = "Aktif oranlar  •  Karta tıklayarak filtreleyin  •  Dereceye çift tıklayarak tabloya geçin."
        if unknown:
            desc += f"      * {unknown} satırda ek oran var."
        self.description.configure(
            text=desc,
            fg=self.c["amber"] if unknown else self.c["slate"],
            wraplength=self.px(740),
            justify="left",
        )

        self._populate_diagnostics(report)
        self.compare_btn.configure(state="normal")
        self.copy_diag_btn.configure(state="normal")
        self.save_btn.configure(state="normal" if report.rows else "disabled")
        self.json_btn.configure(state="normal" if report.rows else "disabled")

        info = f"{len(report.rows)} satır okundu  •  {report.skipped} atlandı  •  {report.diagnostics.key_mode}"
        if report.warnings:
            info += "\n" + report.warnings[0]
        self.status.set(info)
        self.status_label.configure(fg=self.c["amber"] if report.warnings or report.skipped else self.c["teal"])
        self.schedule()

    def _populate_diagnostics(self, report: Report):
        diag = report.diagnostics
        lines = [
            f"Arşiv yolu       : {report.path}",
            f"Kaynak tablo     : {report.source}",
            f"PK2 sürümü       : 0x{report.version:08X}   |   Anahtar: {diag.key_mode}   |   Dizin bloğu: {report.blocks}",
            f"Oran ölçeği      : {report.rate_scale}   |   Bulunan setler: {diag.sets_found}",
            f"Gacha dosyaları  : {', '.join(diag.gacha_files) or '—'}",
            f"ItemData         : {diag.itemdata_read} okundu (listeli: {diag.itemdata_listed}, listelenmemiş kurtarılan: {diag.itemdata_unlisted_recovered}, şifreli: {len(diag.itemdata_encrypted)})",
            f"TextData         : {diag.textdata_read} dosya okundu   |   Dil modu: {report.language_mode}",
            f"Magic Pop Ağacı  : {'Var (' + str(diag.tree_entries) + ' düğüm)' if diag.has_gacha_tree else 'Bulunamadı'}",
            f"NPC Haritası     : {', '.join(diag.npc_map_rows[:3]) or 'Bulunamadı'}",
            f"Pasif ödül       : {sum(not r.active for r in report.rows)}   |   Ek oranlı: {sum(r.uncertain for r in report.rows)}",
            report.loss_text(),
        ]
        if diag.itemdata_encrypted:
            lines.append("Şifreli itemdata : " + ", ".join(diag.itemdata_encrypted[:12]))
        if report.warnings:
            lines.append("")
            lines.append("Uyarılar:")
            for w in report.warnings:
                lines.append(f"  • {w}")

        self.diag_text.configure(state="normal")
        self.diag_text.delete("1.0", "end")
        self.diag_text.insert("1.0", "\n".join(lines))
        self.diag_text.configure(state="disabled")

        self.skip_tree.delete(*self.skip_tree.get_children())
        for i, item in enumerate(diag.skipped_samples):
            self.skip_tree.insert(
                "",
                "end",
                values=(item.file_name, item.line_no, item.reason, item.preview),
                tags=("odd",) if i % 2 else (),
            )

    def _render_diff(self):
        self.diff_tree.delete(*self.diff_tree.get_children())
        if not self.diff_report:
            return
        d = self.diff_report
        self.diff_summary.configure(
            text=(
                f"A: {Path(d.path_a).name}   vs   B: {Path(d.path_b).name}    •    "
                f"Değişen: {d.changed}   |   Sadece A: {d.only_a}   |   Sadece B: {d.only_b}   |   Aynı: {d.same}"
            ),
            fg=self.c["teal"],
        )
        mode_map = {
            "Tümü": None,
            "Oranı Değişen": "changed",
            "Sadece A": "only_a",
            "Sadece B": "only_b",
            "Aynı": "same",
        }
        wanted = mode_map.get(self.diff_filter.get())
        terms = plain(self.diff_query.get()).split()
        status_tr = {"changed": "Değişti", "only_a": "Sadece A", "only_b": "Sadece B", "same": "Aynı"}

        for r in d.rows:
            if wanted and r.status != wanted:
                continue
            hay = plain(f"{r.name} {r.code} {r.item_type} {r.seal} {r.blue}")
            if terms and not all(t in hay for t in terms):
                continue
            set_lbl = "Kazanma" if r.group == 1 else "Kaybetme" if r.group == 2 else f"Set {r.group}"
            self.diff_tree.insert(
                "",
                "end",
                values=(
                    status_tr.get(r.status, r.status),
                    set_lbl,
                    r.name,
                    r.code,
                    r.item_type or "—",
                    r.degree if r.degree is not None else "—",
                    r.seal or "—",
                    r.blue or "—",
                    r.rate_a_text,
                    r.rate_b_text,
                    r.delta_text,
                ),
                tags=(r.status,) if r.status != "same" else (),
            )

    def save(self):
        if not self.report or not self.report.rows or self.busy:
            return
        path = filedialog.asksaveasfilename(
            parent=self.root,
            title="Tüm ödülleri CSV olarak kaydet",
            filetypes=[("CSV", "*.csv")],
            defaultextension=".csv",
            initialfile="MagicPop_Oranlari.csv",
            confirmoverwrite=True,
        )
        if not path:
            return
        try:
            csv_export(path, self.report, self.server.get().strip(), overwrite=True)
        except (OSError, ValueError) as exc:
            messagebox.showerror(
                TITLE,
                str(exc) if isinstance(exc, ValueError) else "CSV kaydedilemedi. Klasörü kontrol edin.",
                parent=self.root,
            )
        else:
            self.status.set(f"CSV kaydedildi  •  {Path(path).name}  •  {self.report.skipped} atlandı")

    def save_json(self):
        if not self.report or not self.report.rows or self.busy:
            return
        path = filedialog.asksaveasfilename(
            parent=self.root,
            title="Tüm raporu JSON olarak kaydet",
            filetypes=[("JSON", "*.json")],
            defaultextension=".json",
            initialfile="MagicPop_Oranlari.json",
            confirmoverwrite=True,
        )
        if not path:
            return
        try:
            json_export(path, self.report, self.server.get().strip(), overwrite=True)
        except (OSError, ValueError) as exc:
            messagebox.showerror(TITLE, str(exc), parent=self.root)
        else:
            self.status.set(f"JSON kaydedildi  •  {Path(path).name}")

    def save_diff_csv(self):
        if not self.diff_report or self.busy:
            return
        path = filedialog.asksaveasfilename(
            parent=self.root,
            title="Karşılaştırma sonucunu CSV olarak kaydet",
            filetypes=[("CSV", "*.csv")],
            defaultextension=".csv",
            initialfile="MagicPop_Karsilastirma.csv",
            confirmoverwrite=True,
        )
        if not path:
            return
        try:
            diff_csv_export(path, self.diff_report, overwrite=True)
        except (OSError, ValueError) as exc:
            messagebox.showerror(TITLE, str(exc), parent=self.root)
        else:
            self.status.set(f"Karşılaştırma CSV kaydedildi  •  {Path(path).name}")
