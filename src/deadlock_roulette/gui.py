"""Dark-themed Tkinter desktop GUI for Deadlock Roulette."""

from __future__ import annotations

import os
import random
import threading
import tkinter as tk
import webbrowser
from tkinter import filedialog, messagebox, ttk

from deadlock_roulette import __version__
from deadlock_roulette.config import RouletteConfig, default_data_dir, load_config, save_config
from deadlock_roulette.deadlock import (
    DeadlockNotFoundError,
    clean_installed_roulette,
    ensure_addons_enabled,
    find_deadlock_root,
    is_addons_enabled,
    launch_deadlock,
    load_manifest,
    pick_roulette_vpk_path,
    save_manifest,
)
from deadlock_roulette.downloader import SkinDownloader
from deadlock_roulette.gamebanana import GameBananaClient
from deadlock_roulette.merger import merge_rolled_skins
from deadlock_roulette.models import HeroCategory, RolledSkin
from deadlock_roulette.roller import SkinRoller

BG_DARK = "#14171d"
BG_CARD = "#1d222b"
BG_INPUT = "#262c38"
FG_TEXT = "#eef2f7"
FG_MUTED = "#98a4b8"
ACCENT = "#e8a849"
ACCENT_HOVER = "#f3ba63"
DANGER = "#d9534f"
SUCCESS = "#5cb85c"


class DeadlockRouletteApp:
    """Main Tkinter window for Deadlock Roulette."""

    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title(f"Deadlock Roulette v{__version__}")
        self.root.geometry("1040x720")
        self.root.minsize(860, 580)
        self.root.configure(bg=BG_DARK)

        self.config: RouletteConfig = load_config()
        self.picks: dict[str, RolledSkin] = {}
        self.heroes_cache: list[HeroCategory] = []
        self._worker: threading.Thread | None = None
        self._cancel_event = threading.Event()

        # Tk variables
        self.var_max_mb = tk.DoubleVar(value=self.config.max_size_mb)
        self.var_allow_nsfw = tk.BooleanVar(value=self.config.allow_nsfw)
        self.var_exclude_obsolete = tk.BooleanVar(value=self.config.exclude_obsolete)
        self.var_min_likes = tk.IntVar(value=self.config.min_likes)
        self.var_seed = tk.StringVar(value="")
        self.var_deadlock_dir = tk.StringVar(value=self.config.deadlock_dir)
        self.var_status = tk.StringVar(value="Ready. Adjust max skin size and click Roll!")
        self.var_summary = tk.StringVar(value="No skins rolled yet.")

        self._setup_styles()
        self._build_ui()
        self._detect_deadlock_initial()
        self._restore_last_manifest()

    def _setup_styles(self) -> None:
        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass

        style.configure("TFrame", background=BG_DARK)
        style.configure("Card.TFrame", background=BG_CARD)
        style.configure("TLabel", background=BG_DARK, foreground=FG_TEXT, font=("Segoe UI", 10))
        style.configure("Card.TLabel", background=BG_CARD, foreground=FG_TEXT, font=("Segoe UI", 10))
        style.configure("Muted.TLabel", background=BG_CARD, foreground=FG_MUTED, font=("Segoe UI", 9))
        style.configure("Title.TLabel", background=BG_DARK, foreground=ACCENT, font=("Segoe UI", 16, "bold"))
        style.configure("Card.TCheckbutton", background=BG_CARD, foreground=FG_TEXT, font=("Segoe UI", 10))
        style.map("Card.TCheckbutton", background=[("active", BG_CARD)])

        style.configure(
            "Treeview",
            background=BG_CARD,
            foreground=FG_TEXT,
            fieldbackground=BG_CARD,
            rowheight=26,
            font=("Segoe UI", 9),
            borderwidth=0,
        )
        style.configure(
            "Treeview.Heading",
            background=BG_INPUT,
            foreground=ACCENT,
            font=("Segoe UI", 9, "bold"),
            relief="flat",
        )
        style.map("Treeview", background=[("selected", "#2e394d")], foreground=[("selected", "#ffffff")])
        style.configure("TProgressbar", troughcolor=BG_INPUT, background=ACCENT, thickness=12)

    def _build_ui(self) -> None:
        outer = ttk.Frame(self.root, padding=14)
        outer.pack(fill=tk.BOTH, expand=True)

        # Header row
        header = ttk.Frame(outer)
        header.pack(fill=tk.X, pady=(0, 10))
        ttk.Label(header, text="DEADLOCK ROULETTE", style="Title.TLabel").pack(side=tk.LEFT)
        ttk.Label(
            header,
            text="  Random GameBanana hero skins before every launch (MP-Safe)",
            foreground=FG_MUTED,
        ).pack(side=tk.LEFT, pady=(4, 0))

        # Deadlock path bar
        path_card = ttk.Frame(outer, style="Card.TFrame", padding=10)
        path_card.pack(fill=tk.X, pady=(0, 10))
        ttk.Label(path_card, text="Deadlock Folder:", style="Card.TLabel").pack(side=tk.LEFT, padx=(0, 8))
        path_entry = tk.Entry(
            path_card,
            textvariable=self.var_deadlock_dir,
            bg=BG_INPUT,
            fg=FG_TEXT,
            insertbackground=FG_TEXT,
            relief=tk.FLAT,
            font=("Segoe UI", 9),
        )
        path_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, ipady=4, padx=(0, 8))
        self._btn(path_card, "Browse...", self._browse_deadlock_dir, bg=BG_INPUT).pack(side=tk.LEFT)

        # Settings card
        cfg_card = ttk.Frame(outer, style="Card.TFrame", padding=10)
        cfg_card.pack(fill=tk.X, pady=(0, 10))

        row1 = ttk.Frame(cfg_card, style="Card.TFrame")
        row1.pack(fill=tk.X, pady=(0, 8))

        ttk.Label(row1, text="Max Skin Size (MB):", style="Card.TLabel").pack(side=tk.LEFT)
        self.lbl_mb = ttk.Label(row1, text=self._mb_label(self.var_max_mb.get()), style="Card.TLabel", width=11)
        self.lbl_mb.pack(side=tk.LEFT, padx=(6, 6))

        slider = tk.Scale(
            row1,
            from_=0,
            to=50,
            resolution=1,
            orient=tk.HORIZONTAL,
            variable=self.var_max_mb,
            command=self._on_mb_change,
            showvalue=False,
            bg=BG_CARD,
            fg=FG_TEXT,
            troughcolor=BG_INPUT,
            activebackground=ACCENT,
            highlightthickness=0,
            length=220,
        )
        slider.pack(side=tk.LEFT, padx=(0, 10))

        mb_spin = tk.Spinbox(
            row1,
            from_=0,
            to=500,
            increment=1,
            textvariable=self.var_max_mb,
            command=lambda: self._on_mb_change(str(self.var_max_mb.get())),
            width=6,
            bg=BG_INPUT,
            fg=FG_TEXT,
            buttonbackground=BG_INPUT,
            relief=tk.FLAT,
        )
        mb_spin.pack(side=tk.LEFT, padx=(0, 16))

        ttk.Checkbutton(
            row1, text="Allow NSFW", variable=self.var_allow_nsfw, style="Card.TCheckbutton"
        ).pack(side=tk.LEFT, padx=(0, 12))
        ttk.Checkbutton(
            row1, text="Exclude Obsolete", variable=self.var_exclude_obsolete, style="Card.TCheckbutton"
        ).pack(side=tk.LEFT, padx=(0, 12))

        ttk.Label(row1, text="Min Likes:", style="Card.TLabel").pack(side=tk.LEFT)
        tk.Spinbox(
            row1,
            from_=0,
            to=1000,
            textvariable=self.var_min_likes,
            width=5,
            bg=BG_INPUT,
            fg=FG_TEXT,
            buttonbackground=BG_INPUT,
            relief=tk.FLAT,
        ).pack(side=tk.LEFT, padx=(4, 12))

        ttk.Label(row1, text="Seed:", style="Card.TLabel").pack(side=tk.LEFT)
        tk.Entry(
            row1,
            textvariable=self.var_seed,
            width=9,
            bg=BG_INPUT,
            fg=FG_TEXT,
            insertbackground=FG_TEXT,
            relief=tk.FLAT,
        ).pack(side=tk.LEFT, padx=(4, 0), ipady=2)

        # Primary action buttons
        row2 = ttk.Frame(cfg_card, style="Card.TFrame")
        row2.pack(fill=tk.X)

        self.btn_roll_launch = self._btn(
            row2,
            "Roll, Install & Launch Deadlock",
            self._start_roll_install_launch,
            bg=ACCENT,
            fg="#111111",
            bold=True,
        )
        self.btn_roll_launch.pack(side=tk.LEFT, padx=(0, 8))

        self.btn_roll = self._btn(row2, "Roll All Skins", self._start_roll_only, bg="#2c3e55")
        self.btn_roll.pack(side=tk.LEFT, padx=(0, 8))

        self.btn_install = self._btn(row2, "Install Rolled Skins", self._start_install_only, bg="#2f5238")
        self.btn_install.pack(side=tk.LEFT, padx=(0, 8))

        self.btn_clean = self._btn(row2, "Remove Roulette VPK", self._clean_roulette, bg="#5a2a2a")
        self.btn_clean.pack(side=tk.LEFT, padx=(0, 8))

        self.btn_cancel = self._btn(row2, "Cancel", self._cancel_work, bg=BG_INPUT)
        self.btn_cancel.configure(state=tk.DISABLED)
        self.btn_cancel.pack(side=tk.RIGHT)

        # Roster table
        table_frame = ttk.Frame(outer, style="Card.TFrame", padding=6)
        table_frame.pack(fill=tk.BOTH, expand=True, pady=(0, 8))

        cols = ("lock", "hero", "skin", "author", "size", "status")
        self.tree = ttk.Treeview(table_frame, columns=cols, show="headings", selectmode="browse")
        self.tree.heading("lock", text="Lock")
        self.tree.heading("hero", text="Hero")
        self.tree.heading("skin", text="Rolled Skin Mod")
        self.tree.heading("author", text="Author")
        self.tree.heading("size", text="Size")
        self.tree.heading("status", text="Status")

        self.tree.column("lock", width=52, anchor=tk.CENTER, stretch=False)
        self.tree.column("hero", width=130, anchor=tk.W, stretch=False)
        self.tree.column("skin", width=410, anchor=tk.W, stretch=True)
        self.tree.column("author", width=140, anchor=tk.W, stretch=False)
        self.tree.column("size", width=85, anchor=tk.E, stretch=False)
        self.tree.column("status", width=110, anchor=tk.CENTER, stretch=False)

        vsb = ttk.Scrollbar(table_frame, orient=tk.VERTICAL, command=self.tree.yview)
        self.tree.configure(yscrollcommand=vsb.set)
        self.tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        vsb.pack(side=tk.RIGHT, fill=tk.Y)
        self.tree.bind("<Double-1>", lambda _e: self._open_selected_mod())

        # Per-hero action bar
        row_actions = ttk.Frame(outer)
        row_actions.pack(fill=tk.X, pady=(0, 8))
        self.btn_lock = self._btn(row_actions, "Lock / Unlock Selected", self._toggle_lock_selected, bg=BG_INPUT)
        self.btn_lock.pack(side=tk.LEFT, padx=(0, 6))
        self.btn_reroll_one = self._btn(row_actions, "Reroll Selected Hero", self._start_reroll_selected, bg=BG_INPUT)
        self.btn_reroll_one.pack(side=tk.LEFT, padx=(0, 6))
        self.btn_open_gb = self._btn(row_actions, "Open on GameBanana", self._open_selected_mod, bg=BG_INPUT)
        self.btn_open_gb.pack(side=tk.LEFT, padx=(0, 6))
        ttk.Label(row_actions, textvariable=self.var_summary, foreground=FG_MUTED).pack(side=tk.RIGHT)

        # Progress bar + status
        prog_frame = ttk.Frame(outer)
        prog_frame.pack(fill=tk.X, pady=(0, 6))
        self.progress = ttk.Progressbar(prog_frame, mode="determinate", maximum=100)
        self.progress.pack(fill=tk.X, pady=(0, 4))
        ttk.Label(prog_frame, textvariable=self.var_status, foreground=ACCENT).pack(anchor=tk.W)

        # Compact log output
        self.log_text = tk.Text(
            outer,
            height=5,
            bg=BG_CARD,
            fg=FG_MUTED,
            relief=tk.FLAT,
            font=("Consolas", 8),
            state=tk.DISABLED,
        )
        self.log_text.pack(fill=tk.X)

    def _btn(
        self,
        parent: tk.Widget,
        text: str,
        command: object,
        bg: str = BG_INPUT,
        fg: str = FG_TEXT,
        bold: bool = False,
    ) -> tk.Button:
        font = ("Segoe UI", 9, "bold") if bold else ("Segoe UI", 9)
        return tk.Button(
            parent,
            text=text,
            command=command,  # type: ignore[arg-type]
            bg=bg,
            fg=fg,
            activebackground=ACCENT_HOVER if bg == ACCENT else "#3a4354",
            activeforeground=fg,
            relief=tk.FLAT,
            padx=12,
            pady=6,
            cursor="hand2",
            font=font,
        )

    @staticmethod
    def _mb_label(val: float) -> str:
        return "Unlimited" if val <= 0 else f"<= {val:g} MB"

    def _on_mb_change(self, raw: str) -> None:
        try:
            val = float(raw)
        except ValueError:
            val = 10.0
        self.lbl_mb.configure(text=self._mb_label(val))

    def _log(self, message: str) -> None:
        def _append() -> None:
            self.log_text.configure(state=tk.NORMAL)
            self.log_text.insert(tk.END, message + "\n")
            self.log_text.see(tk.END)
            self.log_text.configure(state=tk.DISABLED)

        self.root.after(0, _append)

    def _set_busy(self, busy: bool) -> None:
        state = tk.DISABLED if busy else tk.NORMAL
        for btn in (
            self.btn_roll_launch,
            self.btn_roll,
            self.btn_install,
            self.btn_clean,
            self.btn_reroll_one,
        ):
            btn.configure(state=state)
        self.btn_cancel.configure(state=tk.NORMAL if busy else tk.DISABLED)

    def _sync_config_from_ui(self) -> RouletteConfig:
        try:
            self.config.max_size_mb = max(0.0, float(self.var_max_mb.get()))
        except (tk.TclError, ValueError):
            self.config.max_size_mb = 10.0
        self.config.allow_nsfw = bool(self.var_allow_nsfw.get())
        self.config.exclude_obsolete = bool(self.var_exclude_obsolete.get())
        try:
            self.config.min_likes = max(0, int(self.var_min_likes.get()))
        except (tk.TclError, ValueError):
            self.config.min_likes = 0
        self.config.deadlock_dir = self.var_deadlock_dir.get().strip()
        save_config(self.config)
        return self.config

    def _parse_seed(self) -> int | None:
        raw = self.var_seed.get().strip()
        if not raw:
            return None
        try:
            return int(raw)
        except ValueError:
            return abs(hash(raw)) % (2**31)

    def _detect_deadlock_initial(self) -> None:
        try:
            root = find_deadlock_root(self.config.deadlock_dir or None)
            self.var_deadlock_dir.set(str(root))
            addons_on = is_addons_enabled(root)
            self._log(f"Detected Deadlock at {root} (addons mount: {'enabled' if addons_on else 'will enable on install'})")
        except DeadlockNotFoundError:
            self._log("Deadlock folder not auto-detected. Click Browse to select it.")

    def _restore_last_manifest(self) -> None:
        manifest = load_manifest(default_data_dir())
        if not manifest:
            return
        raw_picks = manifest.get("picks")
        if isinstance(raw_picks, dict):
            for hero_name, item in raw_picks.items():
                try:
                    self.picks[hero_name] = RolledSkin.from_dict(item)
                except (KeyError, TypeError, ValueError):
                    continue
            self._refresh_table()
            self._log(
                f"Loaded active roulette VPK ({len(self.picks)} heroes) from {manifest.get('vpk_path', '')}"
            )

    def _browse_deadlock_dir(self) -> None:
        chosen = filedialog.askdirectory(title="Select Deadlock Root Folder (containing game/citadel/gameinfo.gi)")
        if chosen:
            self.var_deadlock_dir.set(chosen)
            self._sync_config_from_ui()

    def _refresh_table(self) -> None:
        self.tree.delete(*self.tree.get_children())
        total_bytes = 0
        for hero_name in sorted(self.picks.keys(), key=str.lower):
            pick = self.picks[hero_name]
            total_bytes += pick.file.filesize
            lock_str = "LOCK" if pick.locked else ""
            self.tree.insert(
                "",
                tk.END,
                iid=hero_name,
                values=(
                    lock_str,
                    hero_name,
                    pick.mod.name,
                    pick.mod.author,
                    f"{pick.file.size_mb:.2f} MB",
                    pick.status,
                ),
            )
        if self.picks:
            self.var_summary.set(
                f"{len(self.picks)} heroes rolled  |  {total_bytes / (1024 * 1024):.1f} MB total download"
            )
        else:
            self.var_summary.set("No skins rolled yet.")

    def _selected_hero_name(self) -> str | None:
        sel = self.tree.selection()
        return str(sel[0]) if sel else None

    def _toggle_lock_selected(self) -> None:
        hero = self._selected_hero_name()
        if not hero or hero not in self.picks:
            return
        self.picks[hero].locked = not self.picks[hero].locked
        self._refresh_table()
        self.tree.selection_set(hero)

    def _open_selected_mod(self) -> None:
        hero = self._selected_hero_name()
        if not hero or hero not in self.picks:
            return
        url = self.picks[hero].mod.profile_url
        if url:
            webbrowser.open(url)

    def _cancel_work(self) -> None:
        self._cancel_event.set()
        self.var_status.set("Cancelling...")

    def _run_in_thread(self, target: object) -> None:
        if self._worker is not None and self._worker.is_alive():
            return
        self._cancel_event.clear()
        self._set_busy(True)
        self._worker = threading.Thread(target=target, daemon=True)  # type: ignore[arg-type]
        self._worker.start()

    def _start_roll_only(self) -> None:
        self._run_in_thread(lambda: self._worker_pipeline(do_roll=True, do_install=False, do_launch=False))

    def _start_install_only(self) -> None:
        if not self.picks:
            messagebox.showinfo("Deadlock Roulette", "Roll skins first before installing.")
            return
        self._run_in_thread(lambda: self._worker_pipeline(do_roll=False, do_install=True, do_launch=False))

    def _start_roll_install_launch(self) -> None:
        self._run_in_thread(lambda: self._worker_pipeline(do_roll=True, do_install=True, do_launch=True))

    def _start_reroll_selected(self) -> None:
        hero_name = self._selected_hero_name()
        if not hero_name or hero_name not in self.picks:
            return
        pick = self.picks[hero_name]

        def _work() -> None:
            try:
                cfg = self._sync_config_from_ui()
                client = GameBananaClient(cache_dir=cfg.resolved_cache_dir())
                roller = SkinRoller(client)
                self.root.after(0, lambda: self.var_status.set(f"Rerolling {hero_name}..."))
                new_pick = roller.roll_hero(
                    hero=pick.hero,
                    config=cfg,
                    rng=random.Random(),
                    extra_excluded_mod_ids={pick.mod.mod_id},
                    cancel_event=self._cancel_event,
                )
                if new_pick is not None:
                    self.picks[hero_name] = new_pick
                    self._log(f"Rerolled {hero_name} -> {new_pick.mod.name} ({new_pick.file.size_mb:.2f} MB)")
                    self.root.after(0, self._refresh_table)
                    self.root.after(0, lambda: self.var_status.set(f"Rerolled {hero_name}."))
                else:
                    self.root.after(0, lambda: self.var_status.set(f"No alternate skin found for {hero_name}."))
            except Exception as exc:  # noqa: BLE001
                self._log(f"Error rerolling {hero_name}: {exc}")
            finally:
                self.root.after(0, lambda: self._set_busy(False))

        self._run_in_thread(_work)

    def _worker_pipeline(self, do_roll: bool, do_install: bool, do_launch: bool) -> None:
        try:
            cfg = self._sync_config_from_ui()
            cache_dir = cfg.resolved_cache_dir()
            client = GameBananaClient(cache_dir=cache_dir)
            roller = SkinRoller(client)
            seed = self._parse_seed()

            if do_roll:
                self.root.after(0, lambda: self.var_status.set("Fetching Deadlock hero categories from GameBanana..."))
                heroes = client.fetch_hero_categories()
                self.heroes_cache = heroes
                locked = {h: p for h, p in self.picks.items() if p.locked}

                def _on_roll(done: int, total: int, hero_name: str, pick: RolledSkin | None) -> None:
                    pct = (done / max(1, total)) * 100
                    if pick is not None:
                        self.picks[hero_name] = pick
                    self.root.after(0, lambda: self.progress.configure(value=pct))
                    self.root.after(0, lambda: self.var_status.set(f"Rolling skins [{done}/{total}] {hero_name}..."))
                    self.root.after(0, self._refresh_table)

                result = roller.roll_all(
                    config=cfg,
                    heroes=heroes,
                    locked_picks=locked,
                    seed=seed,
                    progress_callback=_on_roll,
                    cancel_event=self._cancel_event,
                )
                self.picks = result.picks
                self.root.after(0, self._refresh_table)
                self._log(
                    f"Rolled {len(result.picks)} hero skins ({result.total_mb:.1f} MB total, "
                    f"{len(result.skipped_heroes)} skipped)."
                )
                if self._cancel_event.is_set():
                    self.root.after(0, lambda: self.var_status.set("Cancelled."))
                    return

            if do_install:
                if not self.picks:
                    self.root.after(0, lambda: self.var_status.set("No skins available to install."))
                    return
                deadlock_root = find_deadlock_root(cfg.deadlock_dir or None)
                output_vpk = pick_roulette_vpk_path(
                    deadlock_root, preferred_slot=cfg.pak_slot, data_dir=default_data_dir()
                )
                downloader = SkinDownloader(cache_dir=cache_dir)

                def _on_merge(done: int, total: int, hero_name: str, msg: str) -> None:
                    pct = (done / max(1, total)) * 100
                    self.root.after(0, lambda: self.progress.configure(value=pct))
                    self.root.after(0, lambda: self.var_status.set(f"[{done}/{total}] {hero_name}: {msg}"))
                    self.root.after(0, self._refresh_table)

                self._log(f"Downloading & merging {len(self.picks)} skins into {output_vpk.name}...")
                report = merge_rolled_skins(
                    picks=self.picks,
                    output_vpk=output_vpk,
                    downloader=downloader,
                    config=cfg,
                    roller=roller,
                    progress_callback=_on_merge,
                    cancel_event=self._cancel_event,
                )
                if cfg.auto_enable_addons:
                    ensure_addons_enabled(deadlock_root)
                save_manifest(
                    vpk_path=output_vpk,
                    picks=self.picks,
                    report=report,
                    max_size_mb=cfg.max_size_mb,
                    seed=seed,
                    data_dir=default_data_dir(),
                )
                mb = report.output_size_bytes / (1024 * 1024)
                self._log(
                    f"Installed {output_vpk.name}: {len(report.included_heroes)} heroes, "
                    f"{report.total_entries} entries ({mb:.1f} MB)."
                )
                self.root.after(0, lambda: self.progress.configure(value=100))
                self.root.after(
                    0,
                    lambda: self.var_status.set(
                        f"Installed {len(report.included_heroes)} skins into {output_vpk.name} ({mb:.1f} MB)."
                    ),
                )

                if do_launch and not self._cancel_event.is_set():
                    launched = launch_deadlock(deadlock_root=deadlock_root, extra_args=cfg.launch_args)
                    self._log(f"Launched Deadlock: {launched}")
                    self.root.after(0, lambda: self.var_status.set("Deadlock launched! Have fun!"))
            else:
                self.root.after(0, lambda: self.var_status.set(f"Rolled {len(self.picks)} skins. Click Install or Launch!"))

        except Exception as exc:  # noqa: BLE001
            err_msg = str(exc)
            self._log(f"Error: {err_msg}")
            self.root.after(0, lambda m=err_msg: self.var_status.set(f"Error: {m}"))
            self.root.after(0, lambda m=err_msg: messagebox.showerror("Deadlock Roulette", m))
        finally:
            self.root.after(0, lambda: self._set_busy(False))

    def _clean_roulette(self) -> None:
        removed = clean_installed_roulette(data_dir=default_data_dir())
        self.picks.clear()
        self._refresh_table()
        if removed:
            self._log(f"Removed {removed[0]}")
            self.var_status.set(f"Removed {removed[0].name}. Deadlock restored to vanilla.")
        else:
            self.var_status.set("No active Deadlock Roulette VPK to remove.")


def _run_selftest(app: DeadlockRouletteApp, target: str) -> None:
    import json
    import ssl
    import tempfile
    from pathlib import Path

    from deadlock_roulette.vpk import pack_vpk_from_mapping, read_all_vpk_files

    steps: list[str] = []
    try:
        assert app.tree is not None
        assert app.var_max_mb.get() >= 0
        steps.append("gui-widgets")

        # Verify SSL / HTTPS stack is bundled for GameBanana API
        ctx = ssl.create_default_context()
        assert ctx is not None
        steps.append("ssl-context")

        # Verify VPK v2 pack + read round-trip
        with tempfile.TemporaryDirectory() as tmp:
            vpk_file = Path(tmp) / "selftest_dir.vpk"
            sample = {"models/test/skin.vmdl_c": b"ROULETTE_SELFTEST"}
            pack_vpk_from_mapping(sample, vpk_file)
            assert read_all_vpk_files(vpk_file) == sample
        steps.append("vpk-roundtrip")
        report = {"ok": True, "steps": steps}
    except Exception as exc:  # noqa: BLE001
        report = {"ok": False, "steps": steps, "error": str(exc)}

    if target != "1":
        out = Path(target) / "selftest.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(report, indent=2), encoding="utf-8")
    elif not report["ok"]:
        raise RuntimeError(report.get("error", "selftest failed"))


def main() -> None:
    root = tk.Tk()
    app = DeadlockRouletteApp(root)
    selftest = os.environ.get("DEADLOCK_ROULETTE_GUI_SELFTEST", "").strip()
    if selftest:
        root.update_idletasks()
        _run_selftest(app, selftest)
        root.after(100, root.destroy)
    root.mainloop()


if __name__ == "__main__":
    main()
