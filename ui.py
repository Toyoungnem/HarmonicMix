"""Interface du panneau Serato, séparée du contrôleur app.py.

Identité unique : noir profond, nuances d'orange (ambre, sable, or pâle) et
blanc cassé. Style « platine » : liserés fins, tranches de couleur, jauges LED,
vinyle dessiné, égaliseur animé. Toute la logique (callbacks, pochettes,
recherche, statistiques) est conservée ; ce module ne fait que la présenter.
"""
from __future__ import annotations

import customtkinter as ctk
import math
import random
import tkinter as tk
import tkinter.font as tkfont
from collections import Counter
from tkinter import messagebox
from pathlib import Path
import sys
from io import BytesIO
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageOps

# Palette : axe orange/ambre sur un noir profond « platine tech » — harmonie révisée.
# Les clés gardent les noms historiques pour ne rien casser dans app.py.
COLORS = {
    # Base — noir chaud légèrement bleuté pour profondeur "platine"
    "background": "#0D0B0A",       # noir profond, touche bleue
    "surface": "#161310",          # cartes / panneaux — un ton au-dessus
    "surface_2": "#1D1915",        # cartes secondaires / accents
    "surface_hover": "#231E19",    # hover subtil
    "border": "#2E261D",           # séparateurs discrets
    "border_hover": "#4A3E2D",     # hover séparateurs

    # Texte — blanc cassé chaud avec hiérarchie claire.
    # Les tons secondaires sont tirés de la teinteambre (jamais un gris neutre)
    # pour que le texte secondaire reste dans le monde chromatique de l'appli.
    "text": "#FAF4ED",             # blanc crème pur (meilleur contraste)
    "muted": "#B89A6A",            # texte secondaire — ambre désaturé ≥4.5:1
    "dim": "#9A7E58",              # texte très discret — ≥4.5:1 sur surface

    # Accent principal — orange/ambre "platine" (chaud, pas criard)
    "accent": "#FF8C32",           # orange vif chaleureux — principal
    "accent_dim": "#D4701E",       # version atténuée
    "accent_dark": "#B85C00",      # version foncée (boutons sélectionnés)

    # Accent secondaire — ambre/doré pour "gold" tier & highlights
    "amber": "#FFB84D",            # ambre lumineux
    "amber_dim": "#E0982E",        # version atténuée
    "amber_dark": "#C47C00",       # version foncée

    # Accent tertiaire — violet électrique (complémentaire) pour "blue" tier
    "electric": "#A855F7",         # violet moderne (moins saturé)
    "electric_dim": "#8B40E0",
    "electric_dark": "#7C3AED",

    # Tier aliases (utilisés par scoring.py / cartes)
    "red": "#FF8C32",              # "Très jouée" — accent principal
    "red_dark": "#B85C00",
    "orange": "#FF8C32",           # "Habituelle" — accent principal
    "orange_dark": "#B85C00",
    "yellow": "#FFB84D",           # "Rare en set" — ambre
    "yellow_dark": "#C47C00",
    "blue": "#A855F7",             # "Nouvelle" — violet électrique
    "blue_dark": "#7C3AED",

    # Alias compat (anciens noms)
    "mint": "#FF8C32",
    "mint_dark": "#B85C00",
    "green": "#FF8C32",
    "green_dark": "#B85C00",
    "gold": "#FFB84D",
    "gold_dark": "#C47C00",
    "violet": "#A855F7",
    "violet_dark": "#7C3AED",

    # REC pulse
    "rec": "#FF3B30",              # rouge REC pur (iOS style)
    "rec_glow": "#FF6B5B",         # glow REC plus doux

    # Micro-glow card accents
    "glow_subtle": "#FF8C32",      # liseré glow subtil (accent)
    "glow_strong": "#FFB84D",      # glow fort sélection (amber)
}

FONT = "Segoe UI"
FONT_BOLD = "Segoe UI Semibold"
FONT_LIGHT = "Segoe UI Light"

APP_VERSION = "2.0.0"

# Nom court de chaque palier, affiché sur la carte à côté du rang.
TIER_LABELS = {
    "red": "Très jouée",
    "orange": "Habituelle",
    "yellow": "Rare en set",
    "blue": "Nouvelle",
}
ctk.set_appearance_mode("dark")

# Rayons : 12-16px selon craft-floor (cards 12, rows 8 pour tight groups)
RADIUS_CARD = 12
RADIUS_TILE = 12  # Harmonized to craft-floor limit
RADIUS_ROW = 8
RADIUS_THUMB = 8
RADIUS_BUTTON = 22


def _hex_to_rgb(value):
    value = value.lstrip("#")
    return tuple(int(value[i:i + 2], 16) for i in (0, 2, 4))


def _blend(start, end, amount):
    """Mélange deux couleurs hexadécimales (0 = start, 1 = end)."""
    a, b = _hex_to_rgb(start), _hex_to_rgb(end)
    return "#%02X%02X%02X" % tuple(round(x + (y - x) * amount) for x, y in zip(a, b))


def _rounded(canvas, x0, y0, x1, y1, radius, fill):
    """Rectangle arrondi tracé sur un Canvas (coins lissés)."""
    radius = min(radius, (x1 - x0) / 2, (y1 - y0) / 2)
    points = []
    for cx, cy, start in ((x1 - radius, y1 - radius, 0), (x0 + radius, y1 - radius, 90),
                          (x0 + radius, y0 + radius, 180), (x1 - radius, y0 + radius, 270)):
        for step in range(9):
            angle = math.radians(start + step * 11.25)
            points.extend((cx + radius * math.cos(angle), cy + radius * math.sin(angle)))
    canvas.create_polygon(points, fill=fill, outline=fill, smooth=True)


class LedMeter(tk.Canvas):
    """Jauge à segments façon VU-mètre : segments arrondis, dégradé de couleur
    et décroissance lente (un segment s'éteint en douceur après un pic)."""

    def __init__(self, parent, background, color, segments=26, height=6):
        super().__init__(parent, height=height, bg=background, highlightthickness=0, bd=0)
        self._color = color
        self._segments = segments
        self._height = height
        self._off = _blend(background, COLORS["border"], 0.7)
        self._value = 0.0
        self._target = 0.0
        self._peak = 0.0
        self._job = None
        self._rects = []
        self.bind("<Configure>", lambda _event: self._draw())

    def set(self, fraction, animate=True):
        self._target = max(0.0, min(1.0, float(fraction)))
        if not animate:
            self._value = self._target
            self._peak = max(self._peak, self._target)
            self._draw()
            return
        if self._job is not None:
            try:
                self.winfo_toplevel().after_cancel(self._job)
            except (ValueError, tk.TclError):
                pass
            self._job = None
        self._decay()

    def _decay(self):
        if self._job is not None:
            try:
                self.winfo_toplevel().after_cancel(self._job)
            except (ValueError, tk.TclError):
                pass
        if self._value < self._target:
            self._value += (self._target - self._value) * 0.35
        elif self._value > self._target:
            self._value += (self._target - self._value) * 0.18
        self._peak = max(self._peak * 0.92, self._value)
        self._draw()
        if abs(self._value - self._target) > 0.005 or self._peak > self._value + 0.01:
            self._job = self.winfo_toplevel().after(24, self._decay)
        else:
            self._job = None

    def _draw(self):
        width = self.winfo_width()
        if width <= 1:
            return
        self.delete("all")
        gap = 3
        count = self._segments
        step = (width - gap * (count - 1)) / count
        radius = min(self._height / 2, step / 2)
        lit = self._value * count
        peak = self._peak * count
        for index in range(count):
            x0 = index * (step + gap)
            if index + 0.5 <= lit:
                brightness = 0.45 + 0.55 * index / max(1, count - 1)
                color = _blend(self._off, self._color, brightness)
            elif index + 0.5 <= peak:
                color = _blend(self._off, self._color, 0.5)
            else:
                color = self._off
            if step > self._height:
                self.create_line(x0 + radius, radius, x0 + step - radius, radius,
                                 fill=color, width=self._height, capstyle="round")
            else:
                _rounded(self, x0, 0, x0 + step, self._height,
                         radius=radius, fill=color)


class LoadingScreen:
    """Écran de chargement : halo lumineux animé, barre de progression et
    message. S'affiche au-dessus de l'interface pendant les opérations lentes
    (chargement d'historique, recherche dans le logiciel DJ)."""

    def __init__(self, root):
        self.root = root
        self.overlay = None
        self._pulse = 0.0
        self._job = None
        self._progress = 0.0
        self._target = 0.0
        self._message = ""

    def show(self, message="Chargement…", progress=None):
        c = COLORS
        if self.overlay is not None and self.overlay.winfo_exists():
            self._message = message
            if progress is not None:
                self._target = max(0.0, min(1.0, float(progress)))
            return
        self._message = message
        self._target = max(0.0, min(1.0, float(progress))) if progress is not None else 0.0
        self._progress = 0.0
        self._pulse = 0.0
        self.overlay = ctk.CTkFrame(self.root, fg_color=_blend(c["background"], "#000000", 0.55),
                                    corner_radius=0)
        self.overlay.place(relx=0, rely=0, relwidth=1, relheight=1)
        card = ctk.CTkFrame(self.overlay, fg_color=c["surface"], corner_radius=RADIUS_TILE,
                            border_width=1, border_color=c["border"])
        card.place(relx=0.5, rely=0.5, anchor="center")
        self._card = card
        self._ring = tk.Canvas(card, width=64, height=64, bg=c["surface"],
                               highlightthickness=0, bd=0)
        self._ring.place(relx=0.5, rely=0.35, anchor="center")
        self._label = ctk.CTkLabel(card, text=self._message, text_color=c["muted"],
                                   font=(FONT, 11), anchor="center")
        self._label.place(relx=0.5, rely=0.72, anchor="center")
        self._bar = ctk.CTkProgressBar(card, fg_color=c["surface_2"],
                                      progress_color=c["accent"],
                                      progress_color_hover=c["amber"],
                                      corner_radius=RADIUS_BUTTON, height=6,
                                      width=170)
        self._bar.place(relx=0.5, rely=0.86, anchor="center")
        self._bar.set(0)
        self._pulse_loop()

    def set_progress(self, fraction, message=None):
        self._target = max(0.0, min(1.0, float(fraction)))
        if message is not None:
            self._message = message
            if self._label.winfo_exists():
                self._label.configure(text=message)

    def _pulse_loop(self):
        if self.overlay is None or not self.overlay.winfo_exists():
            return
        self._pulse = (self._pulse + 0.08) % (2 * math.pi)
        if self._progress < self._target:
            self._progress += (self._target - self._progress) * 0.2
        elif self._target >= 1.0 and self._progress > 0.999:
            self._progress = 1.0
        try:
            self._ring.delete("all")
            self._draw_ring()
            self._bar.set(self._progress)
            if self._label.winfo_exists():
                self._label.configure(text=self._message)
        except tk.TclError:
            return
        self._job = self.root.after(24, self._pulse_loop)

    def _draw_ring(self):
        c = COLORS
        w = 64
        cx = w / 2
        r = 26
        self._ring.create_oval(cx - r, cx - r, cx + r, cx + r,
                               outline=_blend(c["surface"], c["border"], 0.5), width=3)
        # Arc de progression animé.
        if self._progress > 0:
            end = -90 + 360 * self._progress
            self._ring.create_arc(cx - r, cx - r, cx + r, cx + r, start=-90,
                                  end=end, fill=c["accent"], width=3, style="pieslice",
                                  outline="")
        # Halo pulsant.
        glow = 0.5 + 0.5 * math.sin(self._pulse)
        halo_r = r + 4 + 4 * glow
        self._ring.create_oval(cx - halo_r, cx - halo_r, cx + halo_r, cx + halo_r,
                               outline=_blend(c["accent"], c["background"], 0.05 + 0.25 * glow),
                               width=1)

    def hide(self):
        if self._job is not None:
            try:
                self.root.after_cancel(self._job)
            except (ValueError, tk.TclError):
                pass
            self._job = None
        if self.overlay is not None:
            try:
                self.overlay.destroy()
            except tk.TclError:
                pass
            self.overlay = None


class SuggestionUI:
    """Présente l'état courant et les suggestions; ne lit aucune donnée Serato."""

    def __init__(self, root: ctk.CTk, on_refresh, on_close, on_search,
                 on_profile_select, on_software_select, on_stats, profile_name="Nel",
                 software="serato", on_cover_request=None):
        self.root = root
        self.on_refresh = on_refresh
        self.on_close = on_close
        self.on_search = on_search
        self.on_profile_select = on_profile_select
        self.on_software_select = on_software_select
        self.on_stats = on_stats
        self.on_cover_request = on_cover_request
        self._cover_cache = {}
        self._cover_targets = {}
        self._ring_cache = {}
        self._logo_cache = {}
        self._vinyl_cache = {}
        self._chip_font = None
        self._eq_active = False
        self._eq_job = None
        self._eq_tick = 0
        self._eq_canvas = None
        self._eq_bars = []
        self.profile_name = profile_name
        self.software = software
        self.topmost = True
        self._selected = None
        self.selected_suggestion = None
        self.loading = LoadingScreen(self.root)
        self._cards = []
        self.root.title("Harmonic Mix")
        self.root.configure(fg_color=COLORS["background"])
        self.root.attributes("-topmost", True)
        self.root.geometry("470x850")
        self.root.minsize(420, 600)
        self.root.protocol("WM_DELETE_WINDOW", self.on_close)
        self.root.bind("<Escape>", lambda _event: self.show_home())
        self.root.bind("<F11>", lambda _event: self.toggle_stats_fullscreen())
        self._themed_root()
        self._build()
        self.set_software(self.software)
        self._place_near_serato()

    def _build(self):
        self.page_host = ctk.CTkFrame(self.root, fg_color=COLORS["background"], corner_radius=0)
        self.page_host.pack(fill="both", expand=True)
        self.home_page = ctk.CTkFrame(self.page_host, fg_color=COLORS["background"], corner_radius=0)
        self.dashboard_page = ctk.CTkFrame(self.page_host, fg_color=COLORS["background"], corner_radius=0)
        self.stats_page = ctk.CTkFrame(self.page_host, fg_color=COLORS["background"], corner_radius=0)
        for page in (self.home_page, self.dashboard_page, self.stats_page):
            page.place(relx=0, rely=0, relwidth=1, relheight=1)
        self._build_home()
        self._build_dashboard()
        self._build_stats()
        self.show_home()

    # ------------------------------------------------------------------
    # Browser surface theming
    # ------------------------------------------------------------------
    def _themed_root(self):
        """Configure browser surfaces: text selection, caret, scrollbars, focus rings."""
        c = COLORS
        try:
            self.root.tk.call("tk", "scaling")
        except tk.TclError:
            pass
        self.root.configure(
            text_selection_fill=c["amber"],
            text_selection_background_color=c["surface"]
        )
        # Caret theming
        self.root.option_add("*Text*foreground", c["text"])
        self.root.option_add("*Text*insertBackground", c["accent"])
        self.root.option_add("*Text*insertborderWidth", 1)
        self.root.option_add("*Text*insertborderColor", c["accent"])
        # Focus rings / underline offset for ttk — themed from palette
        self.root.option_add("*TEntry*foreground", c["text"])
        self.root.option_add("*TEntry*insertBackground", c["accent"])
        self.root.option_add("*TEntry*insertborderWidth", 1)
        self.root.option_add("*TEntry*insertborderColor", c["accent"])
        self.root.option_add("*TEntry*focusBackground", c["surface"])
        self.root.option_add("*TEntry*focusColor", c["accent"])
        self.root.option_add("*TEntry*focusThickness", 2)
        self.root.option_add("*TButton*activeForeground", c["text"])
        self.root.option_add("*TButton*activeBackground", c["surface_hover"])
        self.root.option_add("*TButton*focusColor", c["accent"])
        self.root.option_add("*TButton*focusThickness", 2)
        self.root.option_add("*TButton*relief", "flat")
        self.root.option_add("*TButton*padding", "6 3")
        self.root.option_add("*TButton*anchor", "center")
        # Scrollbars already themed via _scrollbar; add native style hints
        self.root.option_add("*Scrollbar*background", c["surface"])
        self.root.option_add("*Scrollbar*troughColor", c["background"])
        self.root.option_add("*Scrollbar*foreground", c["border"])
        self.root.bind("<Select>", lambda e: None)

    # ------------------------------------------------------------------
    # Utilities
    # ------------------------------------------------------------------
    def _scrollbar(self, surface):
        return dict(scrollbar_fg_color=surface, scrollbar_button_color=COLORS["border"],
                    scrollbar_button_hover_color=COLORS["accent"])

    def _font_chip(self):
        if self._chip_font is None:
            self._chip_font = tkfont.Font(family=FONT_BOLD, size=8)
        return self._chip_font

    def _logo(self, size=34):
        """Logo arrondi ; monogramme dessiné en secours si le fichier manque."""
        if size in self._logo_cache:
            return self._logo_cache[size]
        tint = COLORS["accent"]
        image = None
        logo_path = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent)) / "HarmonicMix.png"
        try:
            with Image.open(logo_path) as source:
                logo = source.convert("RGBA")
            scale = size * 3
            logo = ImageOps.fit(logo, (scale, scale), method=Image.Resampling.LANCZOS)
            mask = Image.new("L", (scale, scale), 0)
            ImageDraw.Draw(mask).ellipse((0, 0, scale - 1, scale - 1), fill=255)
            logo.putalpha(mask)
            image = ctk.CTkImage(light_image=logo, dark_image=logo, size=(size, size))
        except (OSError, ValueError):
            image = None
        if image is None:
            scale = size * 4
            canvas = Image.new("RGBA", (scale, scale), (0, 0, 0, 0))
            draw = ImageDraw.Draw(canvas)
            draw.ellipse((0, 0, scale - 1, scale - 1), fill=_blend(COLORS["surface_2"], tint, 0.16))
            draw.ellipse((6, 6, scale - 7, scale - 7), outline=tint, width=max(2, scale // 18))
            draw.ellipse((scale * 0.38, scale * 0.38, scale * 0.62, scale * 0.62), fill=tint)
            image = ctk.CTkImage(light_image=canvas, dark_image=canvas, size=(size, size))
        self._logo_cache[size] = image
        return image

    def _vinyl(self, size=80):
        """Disque vinyle tech : sillons denses, étiquette orange, reflet diagonal précis."""
        if size in self._vinyl_cache:
            return self._vinyl_cache[size]
        c = COLORS
        scale = 4
        full = size * scale
        center = full / 2
        disc = Image.new("RGBA", (full, full), (0, 0, 0, 0))
        draw = ImageDraw.Draw(disc)
        base = _blend(c["background"], c["surface_2"], 0.5)
        draw.ellipse((0, 0, full - 1, full - 1), fill=base)
        groove = _blend(base, c["border"], 0.6)
        radius = full * 0.47
        while radius > full * 0.18:
            draw.ellipse((center - radius, center - radius, center + radius, center + radius),
                         outline=groove, width=1)
            radius -= full * 0.014
        draw.ellipse((1, 1, full - 2, full - 2), outline=_blend(base, c["border_hover"], 0.5),
                     width=max(2, scale))
        label = full * 0.19
        draw.ellipse((center - label, center - label, center + label, center + label),
                     fill=c["accent"])
        ring = full * 0.12
        draw.ellipse((center - ring, center - ring, center + ring, center + ring),
                     outline=_blend(c["accent"], c["background"], 0.35), width=max(2, scale // 2))
        hole = full * 0.035
        draw.ellipse((center - hole, center - hole, center + hole, center + hole),
                     fill=c["background"])
        # Reflet diagonal net (style platine)
        shine = Image.new("RGBA", (full, full), (0, 0, 0, 0))
        shine_draw = ImageDraw.Draw(shine)
        shine_draw.pieslice((0, 0, full - 1, full - 1), 315, 355,
                            fill=(255, 245, 230, 22))
        shine_draw.pieslice((0, 0, full - 1, full - 1), 135, 175,
                            fill=(255, 245, 230, 14))
        mask = Image.new("L", (full, full), 0)
        ImageDraw.Draw(mask).ellipse((0, 0, full - 1, full - 1), fill=255)
        shine.putalpha(Image.composite(shine.getchannel("A"), Image.new("L", (full, full), 0), mask))
        disc = Image.alpha_composite(disc, shine)
        image = ctk.CTkImage(light_image=disc, dark_image=disc, size=(size, size))
        self._vinyl_cache[size] = image
        return image

    def _waveform(self, parent, width=330, height=20, seed=7, background=None, progress=0.62):
        """Waveform décorative : partie « jouée » en orange, reste en sourdine,
        avec une tête de lecture fine. Les valeurs sont stockées pour un suivi
        de position en temps réel."""
        c = COLORS
        background = background or c["surface"]
        played = c["accent"]
        rest = _blend(background, c["muted"], 0.28)
        canvas = tk.Canvas(parent, width=width, height=height, bg=background,
                           highlightthickness=0, bd=0)
        values = []
        state = seed * 7919
        for _index in range(52):
            state = (state * 1103515245 + 12345) % (2 ** 31)
            values.append(0.22 + 0.78 * ((state >> 16) % 1000) / 1000)
        canvas._hm_values = values
        canvas._hm_width = width
        canvas._hm_height = height
        canvas._hm_seed = seed
        canvas._hm_bg = background
        canvas._hm_progress = progress
        self._redraw_waveform(canvas, progress)
        return canvas

    def _redraw_waveform(self, canvas, progress):
        """Réaffiche la waveform avec une position de lecture donnée."""
        c = COLORS
        values = getattr(canvas, "_hm_values", None)
        if not values:
            return
        width = getattr(canvas, "_hm_width", 330)
        height = getattr(canvas, "_hm_height", 20)
        background = getattr(canvas, "_hm_bg", c["surface"])
        played = c["accent"]
        rest = _blend(background, c["muted"], 0.28)
        canvas.delete("all")
        step = width / len(values)
        middle = height / 2
        head = int(len(values) * progress)
        for index, value in enumerate(values):
            x = index * step + step / 2
            half = max(1.5, (height / 2 - 1) * value)
            canvas.create_line(x, middle - half, x, middle + half,
                               fill=played if index < head else rest,
                               width=max(1, step * 0.4), capstyle="round")
        x = head * step
        canvas.create_line(x, 0, x, height, fill=c["text"], width=1)

    def _update_waveform_position(self, progress):
        """Met à jour la tête de lecture de la waveform (0.0 → 1.0)."""
        if not getattr(self, "_waveform_canvas", None):
            return
        progress = max(0.0, min(1.0, progress))
        self._waveform_progress = progress
        self._redraw_waveform(self._waveform_canvas, progress)

    def _chip(self, icon, text, height=20):
        """Largeur et hauteur d'une pastille (dessinée par _paint_chips)."""
        font = self._font_chip()
        icon_w = self._icon_width(icon, height)
        width = font.measure(text) + height + 6 + icon_w + 5
        return width, height

    @staticmethod
    def _icon_width(icon, height):
        """Largeur d'une icône dessinée (pas de glyph Unicode)."""
        if icon == "♪":
            return 8
        if icon == "◈":
            return height - 4
        if icon == "↻":
            return height
        if icon == "+":
            return height - 4
        return 0

    def _paint_chips(self, canvas, chips, top):
        """Dessine les pastilles sur un Canvas unique : fond arrondi à la taille
        exacte du texte, ce que les labels CustomTkinter ne permettent pas.
        Les icônes sont dessinées (pas d'emoji/Unicode)."""
        font = self._font_chip()
        x = 0
        for chip in chips:
            if len(chip) == 4:
                icon, text, background, foreground = chip
                height = 20
            else:
                icon, text, background, foreground, height = chip
            width, _height = self._chip(icon, text, height)
            _rounded(canvas, x, top, x + width - 1, top + height - 1, height / 2,
                     fill=background)
            y = top + height / 2
            if icon:
                icon_w = self._draw_chip_icon(canvas, icon, x + 8, y, foreground, height)
                canvas.create_text(x + 12 + icon_w, y, text=text, fill=foreground,
                                   font=font, anchor="w")
            else:
                canvas.create_text(x + width / 2, y, text=text, fill=foreground,
                                   font=font, anchor="center")
            x += width + 5

    def _draw_chip_icon(self, canvas, icon_key, x, y, color, size):
        """Dessine une icône vectorielle pour les pastilles.
        Retourne la largeur occupée."""
        half = size / 2
        stroke = max(1.5, size / 12)
        if icon_key == "♪":  # tempo
            # double croche simplifiée
            cx = x
            canvas.create_line(cx, y - half + 2, cx, y + half - 2, fill=color, width=stroke, capstyle="round")
            canvas.create_oval(cx - 3, y + half - 4, cx - 1, y + half - 2, fill=color, outline=color)
            canvas.create_oval(cx + 1, y + half - 4, cx + 3, y + half - 2, fill=color, outline=color)
            canvas.create_oval(cx - 3, y - half + 2, cx - 1, y - half + 4, fill=color, outline=color)
            canvas.create_oval(cx + 1, y - half + 2, cx + 3, y - half + 4, fill=color, outline=color)
            return 8
        elif icon_key == "◈":  # tonalité / camelot
            # losange (diamond)
            pts = [x, y - half + 2, x + half - 2, y, x, y + half - 2, x - half + 2, y]
            canvas.create_polygon(pts, fill="", outline=color, width=stroke)
            return size - 4
        elif icon_key == "↻":  # transition count
            # flèche circulaire
            r = half - 2
            canvas.create_arc(x - r, y - r, x + r, y + r, start=30, extent=270,
                              style="arc", outline=color, width=stroke)
            # pointe
            head_x = x + r * 0.8
            head_y = y - r * 0.5
            canvas.create_polygon(head_x, head_y - 2, head_x + 3, head_y + 1, head_x - 1, head_y + 1,
                                  fill=color, outline=color)
            return size
        elif icon_key == "+":  # jamais enchaînée
            # signe plus fin
            cx = x
            canvas.create_line(cx, y - half + 3, cx, y + half - 3, fill=color, width=stroke, capstyle="round")
            canvas.create_line(cx - half + 3, y, cx + half - 3, y, fill=color, width=stroke, capstyle="round")
            return size - 4
        return 0

    def _icon_canvas(self, button, kind, color, size=20):
        """Place un Canvas d'icône dessinée au centre d'un bouton."""
        # "transparent" n'est pas une couleur Tcl native ; on utilise la
        # couleur de fond du bouton pour que le canvas ne laisse pas de
        # rectangle grossier autour de l'icône.
        try:
            bg = button.cget("fg_color")
            if isinstance(bg, (tuple, list)):
                bg = bg[0] if bg else COLORS["surface"]
        except tk.TclError:
            bg = COLORS["surface"]
        if not isinstance(bg, str) or not bg.startswith("#"):
            bg = COLORS["surface"]
        canvas = tk.Canvas(button, width=size, height=size, bg=bg,
                            highlightthickness=0, bd=0)
        draw = {
            "home": self._draw_home_icon,
            "refresh": self._draw_refresh_icon,
        }.get(kind)
        if draw is not None:
            draw(canvas, color, size)
        return canvas

    def _draw_home_icon(self, canvas, color, size):
        """Maison : toit + base, traits uniformes."""
        stroke = max(1.6, size / 14)
        cx, cy = size / 2, size / 2
        # toit
        canvas.create_line(cx, cy - size * 0.18, cx - size * 0.34, cy + size * 0.04,
                           fill=color, width=stroke, capstyle="round")
        canvas.create_line(cx, cy - size * 0.18, cx + size * 0.34, cy + size * 0.04,
                           fill=color, width=stroke, capstyle="round")
        # murs
        canvas.create_line(cx - size * 0.34, cy + size * 0.04,
                           cx - size * 0.34, cy + size * 0.30, fill=color, width=stroke)
        canvas.create_line(cx + size * 0.34, cy + size * 0.04,
                           cx + size * 0.34, cy + size * 0.30, fill=color, width=stroke)
        # base
        canvas.create_line(cx - size * 0.34, cy + size * 0.30,
                           cx + size * 0.34, cy + size * 0.30, fill=color, width=stroke)
        # porte
        canvas.create_line(cx, cy + size * 0.04, cx, cy + size * 0.30,
                           fill=color, width=max(1.2, stroke * 0.7))

    def _draw_refresh_icon(self, canvas, color, size):
        """Flèche circulaire : deux arcs + pointe, un seul weight."""
        stroke = max(1.6, size / 14)
        cx, cy = size / 2, size / 2
        r = size * 0.30
        # arc de gauche (haut → bas par la gauche)
        canvas.create_arc(cx - r, cy - r, cx + r, cy + r, start=180, extent=180,
                          style="arc", outline=color, width=stroke)
        # pointe en haut
        canvas.create_polygon(cx - r * 0.55, cy - r, cx - r * 0.95, cy - r - 2,
                              cx - r * 0.95, cy - r + 2, fill=color, outline=color)
        # arc de droite (bas → haut par la droite)
        canvas.create_arc(cx - r, cy - r, cx + r, cy + r, start=0, extent=180,
                          style="arc", outline=color, width=stroke)
        # pointe en bas
        canvas.create_polygon(cx + r * 0.55, cy + r, cx + r * 0.95, cy + r + 2,
                              cx + r * 0.95, cy + r - 2, fill=color, outline=color)

    def _build_equalizer(self, parent, background):
        """Petit égaliseur : s'anime tant qu'un morceau est en cours."""
        canvas = tk.Canvas(parent, width=22, height=14, bg=background,
                           highlightthickness=0, bd=0)
        self._eq_canvas = canvas
        self._eq_bars = [
            canvas.create_line(3 + index * 5, 13, 3 + index * 5, 10, width=3,
                               capstyle="round", fill=COLORS["dim"])
            for index in range(4)]
        return canvas

    def _paint_equalizer(self):
        for index, bar in enumerate(self._eq_bars):
            if self._eq_active:
                wave = 0.5 + 0.5 * math.sin(self._eq_tick * 0.55 + index * 1.7)
                wave *= 0.55 + 0.45 * math.sin(self._eq_tick * 0.21 + index * 0.9)
                height = 3 + 9 * max(0.0, min(1.0, wave))
                color = COLORS["accent"]
            else:
                height, color = 3, COLORS["dim"]
            x = 3 + index * 5
            self._eq_canvas.coords(bar, x, 13, x, 13 - height)
            self._eq_canvas.itemconfigure(bar, fill=color)

    def _set_equalizer(self, active):
        active = bool(active)
        if self._eq_canvas is None:
            return
        if active == self._eq_active:
            return
        self._eq_active = active
        if self._eq_job is not None:
            try:
                self.root.after_cancel(self._eq_job)
            except (ValueError, tk.TclError):
                pass
            self._eq_job = None
        if active:
            self._eq_loop()
        else:
            try:
                self._paint_equalizer()
            except tk.TclError:
                pass

    def _eq_loop(self):
        if not self._eq_active:
            return
        self._eq_tick += 1
        try:
            self._paint_equalizer()
        except tk.TclError:
            self._eq_active = False
            return
        self._eq_job = self.root.after(100, self._eq_loop)  # 10 fps — VU-mètre assez fluide

    # ------------------------------------------------------------------
    # Indicateur REC (pulsation) sur la piste en cours
    # ------------------------------------------------------------------
    def _rec_loop(self):
        """Le point REC pulse (1 Hz) et le texte clignote quand l'appareil
        enregistre l'état Serato en direct. La waveform avance aussi."""
        if not getattr(self, "_rec_active", False):
            return
        c = COLORS
        self._rec_phase = getattr(self, "_rec_phase", 0.0) + 0.12
        pulse = 0.5 + 0.5 * math.sin(self._rec_phase)
        try:
            # Point REC pulse
            dot_color = _blend(c["rec"], c["rec_glow"], pulse)
            self.rec_canvas.itemconfigure(self._rec_dot, fill=dot_color)
            # Fond orange pulse derrière le texte
            bg_alpha = 0.15 + 0.5 * pulse
            bg_color = _blend(c["surface"], c["amber"], bg_alpha)
            self.rec_canvas.itemconfigure(self._rec_bg, fill=bg_color, outline="")
            # Texte REC pulse
            text_alpha = 0.35 + 0.65 * pulse
            self.rec_canvas.itemconfigure(
                self._rec_text, fill=_blend(c["dim"], c["rec"], text_alpha))
        except tk.TclError:
            return
        # Avance la tête de lecture de la waveform (boucle)
        if getattr(self, "_waveform_canvas", None):
            self._waveform_progress = (self._waveform_progress + 0.01) % 1.0
            self._redraw_waveform(self._waveform_canvas, self._waveform_progress)
        self._rec_job = self.root.after(50, self._rec_loop)  # 20 fps — pulsation fluide

    def _set_rec(self, active):
        """Active ou désactive le témoin REC (et son animation)."""
        self._rec_active = bool(active)
        c = COLORS
        if not hasattr(self, "_rec_phase"):
            self._rec_phase = 0.0
        if self._rec_active:
            try:
                self.rec_canvas.itemconfigure(self._rec_dot, fill=c["rec"])
                self.rec_canvas.itemconfigure(self._rec_text, fill=c["rec"])
                self.rec_canvas.itemconfigure(self._rec_bg, fill=_blend(c["surface"], c["amber"], 0.2))
            except tk.TclError:
                pass
            if getattr(self, "_rec_job", None) is None:
                self._rec_loop()
        else:
            if getattr(self, "_rec_job", None) is not None:
                try:
                    self.root.after_cancel(self._rec_job)
                except (ValueError, tk.TclError):
                    pass
                self._rec_job = None
            try:
                self.rec_canvas.itemconfigure(self._rec_dot, fill=c["dim"])
                self.rec_canvas.itemconfigure(self._rec_text, fill=c["dim"])
                self.rec_canvas.itemconfigure(self._rec_bg, fill=c["surface"])
            except tk.TclError:
                pass

    # ------------------------------------------------------------------
    # Accueil
    # ------------------------------------------------------------------
    def _build_home(self):
        c = COLORS
        shell = ctk.CTkScrollableFrame(self.home_page, fg_color=c["background"],
                                       corner_radius=0, **self._scrollbar(c["background"]))
        shell.pack(fill="both", expand=True, padx=14, pady=10)

        # Barre du haut : logo, nom en deux tons, profil
        top = ctk.CTkFrame(shell, fg_color="transparent", corner_radius=0)
        top.pack(fill="x", pady=(0, 14))
        mark = ctk.CTkFrame(top, width=42, height=42, fg_color=c["surface"],
                            corner_radius=21, border_width=1, border_color=c["border"])
        mark.pack(side="left")
        mark.pack_propagate(False)
        ctk.CTkLabel(mark, text="", image=self._logo(30)).pack(expand=True)
        brand = ctk.CTkFrame(top, fg_color="transparent", corner_radius=0)
        brand.pack(side="left", padx=11, fill="y")
        wordmark = ctk.CTkFrame(brand, fg_color="transparent", corner_radius=0)
        wordmark.pack(anchor="w", pady=(2, 0))
        ctk.CTkLabel(wordmark, text="Harmonic", text_color=c["text"],
                     font=(FONT_BOLD, 16)).pack(side="left")
        ctk.CTkLabel(wordmark, text=" Mix", text_color=c["accent"],
                     font=(FONT_BOLD, 16)).pack(side="left")
        self.home_software_caption = ctk.CTkLabel(
            brand, text="Compagnon de mix", text_color=c["muted"],
            font=(FONT, 10), anchor="w")
        self.home_software_caption.pack(anchor="w")
        self.home_profile_button = ctk.CTkButton(
            top, text=f"{self.profile_name}", command=self.on_profile_select,
            width=96, height=34, corner_radius=17, fg_color=c["surface"],
            hover_color=c["surface_hover"], text_color=c["text"],
            font=(FONT_BOLD, 11), border_width=1, border_color=c["border"])
        self.home_profile_button.pack(side="right", anchor="n")

        # Salutation : vinyle à droite, waveform « en lecture » dessous
        hero = ctk.CTkFrame(shell, fg_color=c["surface"], corner_radius=RADIUS_TILE,
                            border_width=1, border_color=c["border"], height=112)
        hero.pack(fill="x", pady=(0, 10))
        # Hauteur fixée : sans elle, la waveform (Canvas) fait gonfler la tuile.
        hero.pack_propagate(False)
        accent = ctk.CTkFrame(hero, width=3, height=1, fg_color=c["accent"], corner_radius=2)
        accent.pack(side="left", fill="y", padx=(14, 0), pady=16)
        ctk.CTkLabel(hero, text="", image=self._vinyl(82), fg_color="transparent").pack(
            side="right", padx=(0, 18))
        hero_body = ctk.CTkFrame(hero, fg_color="transparent", corner_radius=0)
        hero_body.pack(side="left", fill="both", expand=True, padx=14, pady=(14, 12))
        greeting = ctk.CTkFrame(hero_body, fg_color="transparent", corner_radius=0)
        greeting.pack(fill="x")
        self.home_username_label = ctk.CTkLabel(
            greeting, text=self.profile_name, text_color=c["text"],
            font=(FONT_LIGHT, 28), anchor="w")
        self.home_username_label.pack(side="left")
        ctk.CTkLabel(hero_body, text="Le morceau qui s'enchaîne naturellement.",
                     text_color=c["muted"], font=(FONT, 10), anchor="w").pack(
                         anchor="w", pady=(0, 9))
        self._waveform_canvas = self._waveform(hero_body, width=214, height=16, seed=3)
        self._waveform_canvas.pack(anchor="w")
        self._waveform_values = self._waveform_canvas._hm_values
        self._waveform_progress = 0.0

        # Choix du logiciel : contrôle segmenté, Dashboard en bout de piste
        track = ctk.CTkFrame(shell, fg_color=c["surface"], corner_radius=28,
                             border_width=1, border_color=c["border"])
        track.pack(fill="x", pady=(0, 10))
        self.software_buttons = {}
        for software_id, label in (("serato", "Serato DJ"), ("traktor", "Traktor")):
            button = ctk.CTkButton(
                track, text=label,
                command=lambda selected=software_id: self.on_software_select(selected),
                height=42, corner_radius=21, fg_color=c["surface"],
                hover_color=c["surface_hover"], text_color=c["muted"],
                font=(FONT_BOLD, 12), border_width=1, border_color=c["surface"])
            button.pack(side="left", fill="x", expand=True, padx=(5 if software_id == "serato" else 2, 2),
                        pady=5)
            self.software_buttons[software_id] = button
        ctk.CTkFrame(track, width=1, height=22, fg_color=c["border"],
                     corner_radius=0).pack(side="left", padx=4)
        self.dashboard_choice_button = ctk.CTkButton(
            track, text="Dashboard", command=self.on_stats, height=42, width=112,
            corner_radius=21, fg_color=c["surface"], hover_color=c["amber_dark"],
            text_color=c["amber"], font=(FONT_BOLD, 12), border_width=0)
        self.dashboard_choice_button.pack(side="left", padx=(2, 5), pady=5)
        self._update_software_buttons()

        # Dernière session
        self.home_status_card = ctk.CTkFrame(shell, fg_color=c["surface_2"],
                                             corner_radius=RADIUS_CARD,
                                             border_width=1, border_color=c["border"])
        self.home_status_card.pack(fill="x", pady=(0, 12))
        self.home_track_label = ctk.CTkLabel(
            self.home_status_card, text="Aucune session détectée", text_color=c["text"],
            font=(FONT_BOLD, 17), anchor="w", justify="left", wraplength=330)
        self.home_track_label.pack(fill="x", padx=18)
        self.home_detail_label = ctk.CTkLabel(
            self.home_status_card, text="Choisis Serato DJ ou Traktor ci-dessus",
            text_color=c["muted"], font=(FONT, 11), anchor="w", justify="left",
            wraplength=330)
        self.home_detail_label.pack(fill="x", padx=18, pady=(2, 14))

        self.home_open_button = ctk.CTkButton(
            shell, text="Découvrir mes suggestions", command=self.show_dashboard,
            height=50, corner_radius=25, fg_color=c["accent"],
            hover_color=_blend(c["accent"], "#FFFFFF", 0.16), text_color="#14100C",
            font=(FONT_BOLD, 13), border_width=0)
        self.home_open_button.pack(fill="x", pady=(0, 8))
        ctk.CTkLabel(shell, text="Choisis une piste, puis cherche-la dans ton logiciel DJ.",
                     text_color=c["dim"], font=(FONT, 10), anchor="center").pack(fill="x")

    # ------------------------------------------------------------------
    # Suggestions
    # ------------------------------------------------------------------
    def _build_dashboard(self):
        c = COLORS
        shell = ctk.CTkFrame(self.dashboard_page, fg_color=c["background"], corner_radius=0)
        shell.pack(fill="both", expand=True, padx=14, pady=12)

        header = ctk.CTkFrame(shell, fg_color="transparent", corner_radius=0)
        header.pack(fill="x", pady=(0, 10))
        brand = ctk.CTkFrame(header, fg_color="transparent", corner_radius=0)
        brand.pack(side="left", fill="x", expand=True)
        wordmark = ctk.CTkFrame(brand, fg_color="transparent", corner_radius=0)
        wordmark.pack(anchor="w")
        ctk.CTkLabel(wordmark, text="Harmonic", text_color=c["text"],
                     font=(FONT_BOLD, 18)).pack(side="left")
        ctk.CTkLabel(wordmark, text=" Mix", text_color=c["accent"],
                     font=(FONT_BOLD, 18)).pack(side="left")
        ctk.CTkLabel(brand, text="La prochaine piste, en harmonie avec ton set",
                     text_color=c["muted"], font=(FONT, 10), anchor="w").pack(
                         anchor="w", pady=(1, 0))
        self.pin_button = ctk.CTkButton(
            header, text="Épinglé", command=self.toggle_topmost, width=100,
            height=34, corner_radius=17, fg_color=c["accent_dark"],
            hover_color=c["surface_hover"], text_color=c["accent"],
            font=(FONT_BOLD, 11), border_width=1, border_color=c["accent_dark"])
        self.pin_button.pack(side="right", anchor="n")

        now = ctk.CTkFrame(shell, fg_color=c["surface"], corner_radius=RADIUS_TILE,
                           border_width=1, border_color=c["border"], height=92)
        now.pack(fill="x", pady=(0, 10))
        now.pack_propagate(False)
        accent = ctk.CTkFrame(now, width=3, height=1, fg_color=c["accent"], corner_radius=2)
        accent.pack(side="left", fill="y", padx=(12, 0), pady=14)
        self.current_cover_label = ctk.CTkLabel(
            now, text="HM", width=60, height=60, fg_color=c["surface_2"],
            text_color=c["electric"], corner_radius=RADIUS_THUMB + 2, font=(FONT_BOLD, 13))
        self.current_cover_label.pack(side="left", padx=(12, 0), pady=16)
        current = ctk.CTkFrame(now, fg_color="transparent", corner_radius=0)
        current.pack(side="left", fill="both", expand=True, padx=13, pady=10)
        current_header = ctk.CTkFrame(current, fg_color="transparent", corner_radius=0)
        current_header.pack(fill="x")
        self._build_equalizer(current_header, c["surface"]).pack(side="left", padx=(8, 0))
        self.rec_canvas = tk.Canvas(current_header, width=44, height=14, bg=c["surface"],
                                    highlightthickness=0, bd=0)
        self.rec_canvas.pack(side="left", padx=(4, 0))
        # Fond arrondi derrière REC (pulse orange)
        self._rec_bg = self.rec_canvas.create_rectangle(12, 2, 40, 12, fill=c["surface"], outline="")
        self._rec_dot = self.rec_canvas.create_oval(5, 3, 11, 9, fill=c["dim"], outline="")
        self._rec_text = self.rec_canvas.create_text(15, 7, text="REC", fill=c["dim"],
                                                     font=(FONT_BOLD, 8), anchor="w")
        self.status_label = ctk.CTkLabel(current_header, text="", text_color=c["accent"],
                                         font=(FONT_BOLD, 9), anchor="e")
        self.status_label.pack(side="right")
        self.current_label = ctk.CTkLabel(
            current, text="En attente de Serato", text_color=c["text"],
            font=(FONT_BOLD, 17), anchor="w", justify="left", wraplength=240)
        self.current_label.pack(fill="x", pady=(3, 0))
        self.detail_label = ctk.CTkLabel(
            current, text="", text_color=c["muted"], font=(FONT, 10), anchor="w",
            justify="left", wraplength=230)
        self.detail_label.pack(fill="x")

        section = ctk.CTkFrame(shell, fg_color="transparent", corner_radius=0)
        # More space above heading than below (12 vs 4)
        section.pack(fill="x", pady=(12, 4))
        self.home_button = ctk.CTkButton(
            section, text="", command=self.show_home, width=34, height=34,
            corner_radius=17, fg_color=c["surface"], hover_color=c["surface_hover"],
            text_color=c["text"], font=(FONT_BOLD, 15), border_width=1,
            border_color=c["border"])
        self._icon_canvas(self.home_button, "home", c["text"]).place(relx=0.5, rely=0.5, anchor="center")
        self.home_button.pack(side="left")
        self.refresh_button = ctk.CTkButton(
            section, text="", command=self.on_refresh, width=34, height=34,
            corner_radius=17, fg_color=c["surface"], hover_color=c["surface_hover"],
            text_color=c["text"], font=(FONT_BOLD, 15), border_width=1,
            border_color=c["border"])
        self._icon_canvas(self.refresh_button, "refresh", c["text"]).place(relx=0.5, rely=0.5, anchor="center")
        self.refresh_button.pack(side="right")

        self.cards = ctk.CTkScrollableFrame(shell, fg_color="transparent",
                                            corner_radius=0, height=60,
                                            **self._scrollbar(c["background"]))
        self.cards.pack(fill="both", expand=True)

        self.load_bar = ctk.CTkFrame(shell, fg_color="transparent", corner_radius=0)
        self.load_hint = ctk.CTkLabel(
            self.load_bar, text="Sélectionne un morceau pour le rechercher dans Serato",
            text_color=c["muted"], font=(FONT, 9), anchor="w")
        self.load_hint.pack(fill="x", padx=3, pady=(0, 3))
        self.search_button = ctk.CTkButton(
            self.load_bar, text="Chercher la piste", state="disabled",
            command=self._search_selected, height=40, corner_radius=20,
            fg_color=c["surface"], hover_color=_blend(c["accent"], "#FFFFFF", 0.16),
            text_color=c["dim"], text_color_disabled=c["dim"],
            font=(FONT_BOLD, 12), border_width=1, border_color=c["border"])
        self.search_button.pack(fill="x")

        # Explication de la piste sélectionnée : un seul bloc, une ligne ou deux.
        self.reason_box = ctk.CTkFrame(shell, fg_color=c["surface"], corner_radius=14,
                                       border_width=1, border_color=c["border"])
        self.reason_label = ctk.CTkLabel(
            self.reason_box,
            text="Sélectionne une piste pour voir pourquoi elle est proposée",
            text_color=c["muted"], font=(FONT, 9), anchor="w", justify="left",
            wraplength=560)
        self.reason_label.pack(fill="x", padx=14, pady=8)

        self.cards.pack_forget()
        self.reason_box.pack(side="bottom", fill="x", pady=(5, 4))
        self.load_bar.pack(side="bottom", fill="x", pady=(4, 0))
        self.cards.pack(fill="both", expand=True)

    # ------------------------------------------------------------------
    # Dashboard / statistiques
    # ------------------------------------------------------------------
    def _build_stats(self):
        c = COLORS
        shell = ctk.CTkFrame(self.stats_page, fg_color=c["background"], corner_radius=0)
        shell.pack(fill="both", expand=True, padx=34, pady=26)

        header = ctk.CTkFrame(shell, fg_color="transparent", corner_radius=0)
        # More space above heading (16) than below (8)
        header.pack(fill="x", pady=(16, 8))
        heading = ctk.CTkFrame(header, fg_color="transparent", corner_radius=0)
        heading.pack(side="left", fill="x", expand=True)
        title_row = ctk.CTkFrame(heading, fg_color="transparent", corner_radius=0)
        title_row.pack(anchor="w")
        ctk.CTkLabel(title_row, text="Harmonic Mix", text_color=c["text"],
                     font=(FONT_LIGHT, 30)).pack(side="left")
        ctk.CTkLabel(title_row, text=f"  /  Dashboard  ·  v{APP_VERSION}",
                     text_color=c["accent"], font=(FONT_LIGHT, 30)).pack(side="left")
        self.stats_software_label = ctk.CTkLabel(
            header, text="SERATO DJ", text_color=c["accent"], fg_color=c["accent_dark"],
            corner_radius=14, height=28, width=104, font=(FONT_BOLD, 11), anchor="center")
        self.stats_software_label.pack(side="right", padx=(10, 16))
        ctk.CTkLabel(header, text="Mise à jour auto · 5 s", text_color=c["muted"],
                     font=(FONT_BOLD, 11), anchor="e").pack(side="right", padx=(0, 14))
        ctk.CTkButton(
            header, text="Accueil", command=self.show_home, height=40,
            corner_radius=20, fg_color=c["surface"], hover_color=c["surface_hover"],
            text_color=c["text"], font=(FONT_BOLD, 12), border_width=1,
            border_color=c["border"]).pack(side="right")

        body = ctk.CTkScrollableFrame(shell, fg_color="transparent", corner_radius=0,
                                      **self._scrollbar(c["background"]))
        body.pack(fill="both", expand=True)

        # Hero-metric KPI row: big number, small label below (not eyebrow above)
        kpi_row = ctk.CTkFrame(body, fg_color="transparent", corner_radius=0)
        kpi_row.pack(fill="x", pady=(0, 12))
        self.stats_kpi_values = {}
        for index, (key, label_text) in enumerate((
            ("sessions", "SETS ANALYSÉS"),
            ("tracks", "MORCEAUX JOUÉS"),
            ("transition_count", "TRANSITIONS REJOUÉES"),
            ("distinct_transitions", "ENCHAÎNEMENTS DISTINCTS"),
        )):
            card = ctk.CTkFrame(kpi_row, fg_color=c["surface"], corner_radius=RADIUS_CARD,
                                border_width=1, border_color=c["border"])
            card.grid(row=0, column=index, sticky="ew", padx=(0 if index == 0 else 10, 0))
            kpi_row.grid_columnconfigure(index, weight=1, uniform="kpi")
            # Hero metric: big number first
            value = ctk.CTkLabel(card, text="0", text_color=c["text"],
                                 font=(FONT_LIGHT, 38), anchor="center")
            value.pack(anchor="center", padx=20, pady=(18, 2))
            # Small label below the number
            ctk.CTkLabel(card, text=label_text, text_color=c["muted"],
                         font=(FONT, 9), anchor="center").pack(anchor="center", padx=20,
                                                                pady=(0, 14))
            self.stats_kpi_values[key] = value

        analytics = ctk.CTkFrame(body, fg_color="transparent", corner_radius=0)
        analytics.pack(fill="both", expand=True)
        analytics.grid_columnconfigure(0, weight=7, uniform="analytics")
        analytics.grid_columnconfigure(1, weight=4, uniform="analytics")
        # Transitions card - no eyebrow label
        transitions_card = ctk.CTkFrame(analytics, fg_color=c["surface"],
                                        corner_radius=RADIUS_CARD, border_width=1,
                                        border_color=c["border"])
        transitions_card.grid(row=0, column=0, sticky="nsew", padx=(0, 10))
        self.stats_transitions_list = ctk.CTkScrollableFrame(
            transitions_card, fg_color="transparent", corner_radius=0,
            **self._scrollbar(c["surface"]))
        self.stats_transitions_list.pack(fill="both", expand=True, padx=10, pady=(14, 12))

        # Destinations card - no eyebrow label
        destinations_card = ctk.CTkFrame(analytics, fg_color=c["surface"],
                                         corner_radius=RADIUS_CARD, border_width=1,
                                         border_color=c["border"])
        destinations_card.grid(row=0, column=1, sticky="nsew", padx=(10, 0))
        self.stats_destinations_list = ctk.CTkScrollableFrame(
            destinations_card, fg_color="transparent", corner_radius=0,
            **self._scrollbar(c["surface"]))
        self.stats_destinations_list.pack(fill="both", expand=True, padx=10, pady=(14, 12))

        # Trend card - no eyebrow label
        trend_card = ctk.CTkFrame(body, fg_color=c["surface"], corner_radius=RADIUS_CARD,
                                  border_width=1, border_color=c["border"])
        trend_card.pack(fill="x", pady=(12, 0))
        self.stats_genre_chart = tk.Canvas(trend_card, height=430, bg=c["surface"],
                                           highlightthickness=0, bd=0)
        self.stats_genre_chart.pack(fill="x", padx=18, pady=(18, 14))

        self.stats_footer = ctk.CTkLabel(
            body, text="Les statistiques sont calculées localement depuis ton historique.",
            text_color=c["dim"], font=(FONT, 11), anchor="w")
        self.stats_footer.pack(fill="x", pady=(14, 0))

    def _render_stats(self, stats):
        c = COLORS
        self.stats_software_label.configure(text=stats["software"].upper())
        for key, label in self.stats_kpi_values.items():
            value = int(stats[key])
            label.configure(
                text=self._format_metric(value),
                font=(FONT_LIGHT, 38 if value < 100_000 else 30 if value < 10_000_000 else 24))
        for widget in self.stats_transitions_list.winfo_children():
            widget.destroy()
        for widget in self.stats_destinations_list.winfo_children():
            widget.destroy()

        top = stats["top_transitions"]
        if not top:
            ctk.CTkLabel(self.stats_transitions_list,
                         text="Aucune transition enregistrée pour le moment.",
                         text_color=c["muted"], font=(FONT, 12), anchor="w").pack(
                             fill="x", padx=10, pady=16)
        for rank, row in enumerate(top, 1):
            line = ctk.CTkFrame(self.stats_transitions_list, fg_color=c["surface_2"],
                                corner_radius=RADIUS_ROW, border_width=1,
                                border_color=c["border"])
            line.pack(fill="x", padx=2, pady=3)
            ctk.CTkLabel(line, text=f"{rank:02}", width=30, height=30, corner_radius=15,
                         fg_color=c["accent_dark"], text_color=c["accent"],
                         font=(FONT_BOLD, 10)).pack(side="left", padx=10, pady=8)
            source_cover = ctk.CTkLabel(line, text="HM", width=36, height=36,
                                        fg_color=c["surface"], text_color=c["electric"],
                                        corner_radius=RADIUS_THUMB - 4,
                                        font=(FONT_BOLD, 9))
            source_cover.pack(side="left", padx=(0, 4), pady=6)
            self._request_cover(row["source_path"], source_cover, 36)
            target_cover = ctk.CTkLabel(line, text="HM", width=36, height=36,
                                        fg_color=c["surface"], text_color=c["accent"],
                                        corner_radius=RADIUS_THUMB - 4,
                                        font=(FONT_BOLD, 9))
            target_cover.pack(side="left", padx=(0, 8), pady=6)
            self._request_cover(row["target_path"], target_cover, 36)
            text_frame = ctk.CTkFrame(line, fg_color="transparent", corner_radius=0)
            text_frame.pack(side="left", fill="x", expand=True, padx=(2, 8), pady=7)
            source = row["source_title"] or Path(row["source_path"]).stem
            target = row["target_title"] or Path(row["target_path"]).stem
            ctk.CTkLabel(text_frame, text=f"{source}  →  {target}", text_color=c["text"],
                         font=(FONT_BOLD, 12), anchor="w", justify="left",
                         wraplength=520).pack(fill="x")
            ctk.CTkLabel(line, text=self._format_compact(row["count"]), width=62,
                         text_color=c["accent"], font=(FONT_BOLD, 14)).pack(side="right",
                                                                         padx=14)

        destinations = stats["destinations"]
        if not destinations:
            ctk.CTkLabel(self.stats_destinations_list, text="Pas encore assez de sets.",
                         text_color=c["muted"], font=(FONT, 12), anchor="w").pack(
                             fill="x", padx=10, pady=16)
        for rank, item in enumerate(destinations, 1):
            row = ctk.CTkFrame(self.stats_destinations_list, fg_color=c["surface_2"],
                               corner_radius=RADIUS_ROW, border_width=1,
                               border_color=c["border"])
            row.pack(fill="x", padx=2, pady=3)
            ctk.CTkLabel(row, text=f"{rank:02}", width=30, height=30, corner_radius=15,
                         fg_color=c["electric_dark"], text_color=c["electric"],
                         font=(FONT_BOLD, 9)).pack(side="left", padx=10, pady=8)
            cover_label = ctk.CTkLabel(row, text="HM", width=38, height=38,
                                       fg_color=c["surface"], text_color=c["electric"],
                                       corner_radius=RADIUS_THUMB - 4,
                                       font=(FONT_BOLD, 9))
            cover_label.pack(side="left", padx=(0, 8), pady=6)
            self._request_cover(item.get("path"), cover_label, 38)
            ctk.CTkLabel(row, text=item["title"], text_color=c["text"],
                         font=(FONT_BOLD, 12), anchor="w", justify="left",
                         wraplength=250).pack(side="left", fill="x", expand=True)
            ctk.CTkLabel(row, text=self._format_compact(item["count"]), width=58,
                         text_color=c["electric"], font=(FONT_BOLD, 13)).pack(side="right",
                                                                            padx=12)

        state = "session en cours" if stats["active_session"] else "dernière session archivée"
        self.stats_footer.configure(
            text=f"Source : {stats['software']}  ·  Dernier set : {stats['last_session']}"
                 f"  ·  {state}  ·  Échap pour revenir")
        self._stats_data = stats
        self.root.after_idle(self._draw_stats_charts)

    @staticmethod
    def _format_metric(value):
        if value >= 10_000_000:
            return f"{value / 1_000_000:.1f} M"
        if value >= 1_000_000:
            return f"{value / 1_000_000:.2f} M"
        return f"{value:,}".replace(",", " ")

    @staticmethod
    def _format_compact(value):
        return f"{SuggestionUI._compact_number(value)}×"

    @staticmethod
    def _compact_number(value):
        value = int(value)
        if value >= 1_000_000:
            return f"{value / 1_000_000:.1f} M"
        if value >= 10_000:
            return f"{value / 1_000:.1f} k"
        return str(value)

    # ------------------------------------------------------------------
    # Pochettes
    # ------------------------------------------------------------------
    def _request_cover(self, path, label, size):
        if not path:
            if getattr(label, "_hm_cover_path", None) is not None:
                label.configure(text="HM", image=None)
                label._hm_cover_path = None
            return
        key = str(path).casefold()
        if getattr(label, "_hm_cover_path", None) == key:
            return
        if hasattr(label, "_hm_cover_path"):
            label.configure(text="HM", image=None)
        label._hm_cover_path = key
        cache_key = (key, size)
        image = self._cover_cache.get(cache_key)
        if image is not None:
            label.configure(text="", image=image)
            return
        raw = self._cover_cache.get(key)
        if isinstance(raw, bytes):
            image = self._make_cover_image(key, size, raw)
            if image is not None:
                label.configure(text="", image=image)
            return
        if key in self._cover_cache:
            return
        self._cover_targets.setdefault(key, []).append((label, size))
        if self.on_cover_request:
            self._cover_cache[key] = False  # Requête déjà lancée.
            self.on_cover_request(str(path))

    def set_cover(self, path, image_data):
        """Applique sur le thread UI une pochette extraite en arrière-plan."""
        key = str(path).casefold()
        targets = self._cover_targets.pop(key, [])
        valid_data = None
        if image_data:
            try:
                with Image.open(BytesIO(image_data)) as cover:
                    cover.verify()
                valid_data = image_data
            except (OSError, ValueError):
                valid_data = None
        self._cover_cache[key] = valid_data
        for label, size in targets:
            try:
                image = self._make_cover_image(key, size, valid_data) if valid_data else None
                if image is not None:
                    label.configure(text="", image=image)
            except tk.TclError:
                continue

    def _make_cover_image(self, key, size, image_data):
        """Pochette carrée, coins arrondis, sans bandes : l'image remplit le
        cadre (recadrage centré) puis reçoit un léger assombrissement pour que
        le texte des listes reste lisible à côté."""
        cache_key = (key, size)
        if cache_key in self._cover_cache:
            return self._cover_cache[cache_key]
        try:
            with Image.open(BytesIO(image_data)) as cover:
                art = cover.convert("RGB")
                if art.width < 4 or art.height < 4:
                    return None
                sharpness = abs(art.width - art.height) / max(art.width, art.height)
                full = size * 3
                if sharpness < 0.25:
                    # Pochette à peu près carrée : recadrage centré, aucun vide.
                    art = ImageOps.fit(art, (full, full), method=Image.Resampling.LANCZOS)
                else:
                    # Image très allongée (photo de groupe, scan) : on la garde
                    # entière sur un fond tiré de ses propres couleurs.
                    contained = ImageOps.contain(art, (full, full),
                                                 method=Image.Resampling.LANCZOS)
                    backdrop = ImageOps.fit(art, (full, full),
                                            method=Image.Resampling.BILINEAR)
                    backdrop = backdrop.filter(ImageFilter.GaussianBlur(full / 12))
                    backdrop = ImageEnhance.Brightness(backdrop).enhance(0.55)
                    backdrop.paste(contained, ((full - contained.width) // 2,
                                               (full - contained.height) // 2))
                    art = backdrop
                art = ImageEnhance.Brightness(art).enhance(0.94)
                mask = Image.new("L", (full, full), 0)
                ImageDraw.Draw(mask).rounded_rectangle(
                    (0, 0, full - 1, full - 1), radius=size // 3, fill=255)
                art = art.convert("RGBA")
                art.putalpha(mask)
                image = ctk.CTkImage(light_image=art, dark_image=art, size=(size, size))
            self._cover_cache[cache_key] = image
            return image
        except (OSError, ValueError):
            return None

    # ------------------------------------------------------------------
    # Graphiques
    # ------------------------------------------------------------------
    def _score_ring(self, score, color, size=54, thickness=5):
        """Anneau de score lissé ; `score` peut être flottant (animation)."""
        key = (round(max(0.0, min(100.0, score)), 1), color, size)
        cached = self._ring_cache.get(key)
        if cached is not None:
            return cached
        scale = 4
        full = size * scale
        stroke = thickness * scale
        pad = stroke // 2 + scale
        box = (pad, pad, full - pad, full - pad)
        image = Image.new("RGBA", (full, full), (0, 0, 0, 0))
        draw = ImageDraw.Draw(image)
        draw.ellipse(box, outline=_blend(COLORS["surface"], color, 0.22), width=stroke)
        percent = key[0]
        if percent > 0:
            end = -90 + 360 * percent / 100
            draw.arc(box, start=-90, end=end, fill=color, width=stroke)
            radius = (full - 2 * pad) / 2
            center = full / 2
            cap = stroke / 2
            for angle in (-90, end):
                x = center + radius * math.cos(math.radians(angle))
                y = center + radius * math.sin(math.radians(angle))
                draw.ellipse((x - cap, y - cap, x + cap, y + cap), fill=color)
        ring = ctk.CTkImage(light_image=image, dark_image=image, size=(size, size))
        self._ring_cache[key] = ring
        return ring

    @staticmethod
    def _draw_kpi_icon(canvas, kind, color, background=None):
        background = background or COLORS["surface"]
        if kind == "sessions":
            canvas.create_rectangle(6, 7, 26, 26, outline=color, width=2)
            canvas.create_line(6, 13, 26, 13, fill=color, width=2)
            canvas.create_line(11, 4, 11, 10, fill=color, width=2)
            canvas.create_line(21, 4, 21, 10, fill=color, width=2)
            canvas.create_oval(11, 17, 14, 20, fill=color, outline=color)
            canvas.create_oval(18, 17, 21, 20, fill=color, outline=color)
        elif kind == "tracks":
            canvas.create_oval(4, 4, 28, 28, outline=color, width=2)
            canvas.create_oval(10, 10, 22, 22, outline=color, width=2)
            canvas.create_oval(14, 14, 18, 18, fill=color, outline=color)
        elif kind == "transition_count":
            canvas.create_line(5, 9, 25, 9, fill=color, width=2, arrow="last")
            canvas.create_line(27, 22, 7, 22, fill=color, width=2, arrow="last")
            canvas.create_line(9, 16, 23, 16, fill=color, width=2, arrow="last")
        else:
            canvas.create_line(8, 8, 24, 24, fill=color, width=2)
            canvas.create_line(8, 24, 24, 8, fill=color, width=2)
            for x, y in ((8, 8), (24, 24), (8, 24), (24, 8)):
                canvas.create_oval(x - 3, y - 3, x + 3, y + 3, fill=background,
                                   outline=color, width=2)

    def _draw_stats_charts(self):
        if not hasattr(self, "_stats_data"):
            return
        self._draw_genre_timeline(self.stats_genre_chart,
                                  self._stats_data.get("session_activity", []))

    def _draw_genre_timeline(self, canvas, sessions):
        c = COLORS
        canvas.delete("all")
        self._stats_animation_generation = getattr(self, "_stats_animation_generation", 0) + 1
        generation = self._stats_animation_generation
        width = max(canvas.winfo_width(), 520)
        data = sessions[-12:]
        if not data:
            canvas.create_text(18, 36, fill=c["muted"], anchor="w", font=(FONT, 11),
                               text="Les styles apparaîtront dès qu'un set avec des tags "
                                    "de genre sera analysé.")
            return
        colors = [c["accent"], c["orange"], c["electric"], c["amber"]]
        totals = Counter()
        for session in data:
            totals.update({name: int(count)
                           for name, count in session.get("genres", {}).items()})
        top_genres = [name for name, _ in totals.most_common(4)]
        categories = top_genres + ["Autres / sans tag"]
        palette = colors[:len(top_genres)] + [c["border"]]
        legend_x, legend_row = 120, 0
        legend_right = width - 14
        for name, color in zip(categories, palette):
            label = name[:14]
            entry_width = min(150, max(88, len(label) * 6 + 30))
            if legend_x + entry_width > legend_right and legend_x > 120:
                legend_row += 1
                legend_x = 120
            legend_y = 10 + legend_row * 19
            canvas.create_rectangle(legend_x, legend_y, legend_x + 10, legend_y + 10,
                                    fill=color, outline="")
            canvas.create_text(legend_x + 16, legend_y + 5, text=label, fill=c["muted"],
                               anchor="w", font=(FONT, 9))
            legend_x += entry_width

        chart_x = 120
        right = width - 190
        chart_width = max(90, right - chart_x)
        row_height = 24
        top_y = 42 + legend_row * 19
        canvas.configure(height=max(300, top_y + len(data) * row_height + 22))
        for step in range(5):
            x = chart_x + chart_width * step / 4
            canvas.create_line(x, top_y - 4, x, top_y + len(data) * row_height,
                               fill=c["border"], dash=(2, 4))
            canvas.create_text(x, top_y - 8, text=f"{step * 25}%", fill=c["dim"],
                               anchor="s", font=(FONT, 8))

        animated_bars = []
        for index, session in enumerate(data):
            y = top_y + index * row_height
            canvas.create_text(4, y + 8, text=session.get("label", f"Set {index + 1}"),
                               fill=c["text"], anchor="w", font=(FONT_BOLD, 9))
            genre_counts = {name: int(count)
                            for name, count in session.get("genres", {}).items()}
            track_count = max(0, int(session.get("tracks", 0)))
            selected = [genre_counts.get(name, 0) for name in top_genres]
            known_total = sum(genre_counts.values())
            other_total = max(0, track_count - min(track_count, known_total))
            other_total += sum(count for name, count in genre_counts.items()
                               if name not in top_genres)
            segments = selected + [other_total]
            segment_total = sum(segments)
            if segment_total:
                x = chart_x
                for segment, color in zip(segments, palette):
                    if segment <= 0:
                        continue
                    segment_width = chart_width * segment / segment_total
                    item = canvas.create_rectangle(x, y, x, y + 16, fill=color,
                                                   outline=c["surface"])
                    animated_bars.append((item, x, x + segment_width, y))
                    x += segment_width
            else:
                canvas.create_text(chart_x + 4, y + 8, text="Genres non renseignés",
                                   fill=c["muted"], anchor="w", font=(FONT, 8))
            avg_bpm = session.get("average_bpm")
            bpm_text = f" · {avg_bpm:g} BPM" if avg_bpm else ""
            track_text = f"{self._compact_number(track_count)} titres"
            transition_text = f"{self._compact_number(session.get('transitions', 0))} trans."
            canvas.create_text(width - 6, y + 8, fill=c["muted"], anchor="e",
                               font=(FONT, 8),
                               text=f"{track_text} · {transition_text}{bpm_text}")

        self._animate_stats_bars(animated_bars, generation, 0)

    def _animate_stats_bars(self, bars, generation, frame):
        if generation != getattr(self, "_stats_animation_generation", None):
            return
        progress = min(1.0, frame / 12)
        eased = 1 - (1 - progress) ** 3
        for item, start_x, end_x, y in bars:
            self.stats_genre_chart.coords(item, start_x, y,
                                          start_x + (end_x - start_x) * eased, y + 16)
        if progress < 1:
            self.root.after(16, self._animate_stats_bars, bars, generation, frame + 1)

    # ------------------------------------------------------------------
    # Fenêtre et navigation
    # ------------------------------------------------------------------
    def _place_near_serato(self):
        self._set_page_geometry(470, 850)

    def _set_page_geometry(self, preferred_width, preferred_height):
        screen_w = self.root.winfo_screenwidth()
        screen_h = self.root.winfo_screenheight()
        width = min(preferred_width, screen_w - 28)
        target_height = min(preferred_height, int(screen_h * 0.61))
        height = min(max(600, target_height), screen_h - 28)
        x = screen_w - width - 14
        y = screen_h - height - 14
        self.root.geometry(f"{width}x{height}+{x}+{y}")

    def toggle_topmost(self):
        self.set_topmost(not self.topmost)

    def set_topmost(self, enabled):
        self.topmost = bool(enabled)
        self.root.attributes("-topmost", self.topmost)
        c = COLORS
        if self.topmost:
            # État épinglé : fond orange, texte foncé, pas de hover
            self.pin_button.configure(
                text="●  Épinglé",
                fg_color=c["amber"],
                text_color="#14100C",
                border_color=c["amber"],
                border_width=2,
                hover_color=c["amber"])
        else:
            # État libre : standard
            self.pin_button.configure(
                text="Libre",
                fg_color=c["surface"],
                text_color=c["muted"],
                border_color=c["surface"],
                border_width=1,
                hover_color=c["surface_hover"])

    def _fade_to_page(self, page, geometry=None):
        """Transition par fondu (120 ms) avant d'afficher une page.
        Un overlay noir s'épaissit puis s'évanouit ; la page cible est
        tkraise() une fois l'animation terminée."""
        c = COLORS
        if not page.winfo_exists():
            return
        overlay = tk.Canvas(self.page_host, bg=c["background"], highlightthickness=0, bd=0)
        overlay.place(relx=0, rely=0, relwidth=1, relheight=1)
        # La page actuelle est masquée par l'overlay ; on la relève après.
        page.tkraise()
        page.lower(overlay)
        token = {"overlay": overlay, "page": page}

        def step(frame):
            if not overlay.winfo_exists():
                return
            progress = min(1.0, frame / 8)
            eased = progress * progress * (3 - 2 * progress)  # smoothstep
            try:
                overlay.create_rectangle(0, 0, 1, 1, fill=_blend(c["background"],
                                                                  "#000000", eased * 0.85))
            except tk.TclError:
                return
            if progress < 1:
                self.root.after(15, step, frame + 1)
            else:
                try:
                    overlay.destroy()
                except tk.TclError:
                    pass

        step(1)

    def show_home(self):
        self.root.attributes("-fullscreen", False)
        self.active_page = "home"
        self._set_page_geometry(470, 850)
        self._fade_to_page(self.home_page)

    def show_dashboard(self):
        self.root.attributes("-fullscreen", False)
        self.active_page = "suggestions"
        self._set_page_geometry(470, 850)
        self._fade_to_page(self.dashboard_page)

    def show_stats(self, stats):
        self.active_page = "stats"
        self._render_stats(stats)
        self.root.attributes("-fullscreen", True)
        self._fade_to_page(self.stats_page)
        # Le canvas des genres est dimensionné une fois la page affichée.
        self.root.after(180, self._draw_stats_charts)
        self.root.bind("<Configure>", self._on_stats_resize)

    def _on_stats_resize(self, event=None):
        if getattr(self, "active_page", "home") != "stats":
            return
        if event is not None and getattr(event, "widget", None) is not self.root:
            return
        pending = getattr(self, "_stats_resize_job", None)
        if pending:
            try:
                self.root.after_cancel(pending)
            except (ValueError, tk.TclError):
                pass
        self._stats_resize_job = self.root.after(120, self._draw_stats_charts)

    def toggle_stats_fullscreen(self):
        if getattr(self, "active_page", "home") == "stats":
            current = self.root.attributes("-fullscreen") in (True, 1, "1", "true")
            self.root.attributes("-fullscreen", not current)

    def set_profile(self, name):
        self.profile_name = name
        self.home_profile_button.configure(text=f"{name}")
        self.home_username_label.configure(text=f" {name}")
        self.home_track_label.configure(text=f"En attente de {self._software_name()}")

    def _software_name(self):
        return "Serato DJ" if self.software == "serato" else "Traktor"

    def set_software(self, software):
        self.software = software if software in {"serato", "traktor"} else "serato"
        self._update_software_buttons()
        label = self._software_name()
        self.root.title(f"{label} · Harmonic Mix")
        self.home_software_caption.configure(text=f"{label}  ·  Compagnon de mix")
        self.current_label.configure(text=f"En attente de {label}")
        self.home_track_label.configure(text=f"En attente de {label}")
        self.search_button.configure(text=f"Chercher dans {label}")
        self.load_hint.configure(text=f"Sélectionne un morceau pour le rechercher dans {label}")
        self.home_open_button.configure(
            text=f"Découvrir mes suggestions {label}")

    def _update_software_buttons(self):
        c = COLORS
        for software_id, button in self.software_buttons.items():
            selected = software_id == self.software
            if selected:
                # Sélectionné : fond plus profond, texte accent, bordure accent, pas de hover
                button.configure(
                    fg_color=c["surface_2"],
                    text_color=c["accent"],
                    border_color=c["accent"],
                    border_width=2,
                    hover_color=c["surface_2"])
            else:
                button.configure(
                    fg_color=c["surface"],
                    text_color=c["muted"],
                    border_color=c["surface"],
                    border_width=1,
                    hover_color=c["surface_hover"])

    def show_error(self, message):
        self.status_label.configure(text="Erreur", text_color=COLORS["amber"])
        self.reason_label.configure(text=message)

    # ------------------------------------------------------------------
    # Recherche dans le logiciel DJ
    # ------------------------------------------------------------------
    def _set_search_state(self, state):
        c = COLORS
        enabled = state == "normal"
        self.search_button.configure(
            state=state,
            fg_color=c["accent"] if enabled else c["surface"],
            hover_color=_blend(c["accent"], "#FFFFFF", 0.16),
            text_color="#14100C" if enabled else c["dim"],
            border_color=c["accent"] if enabled else c["border"])

    def _search_selected(self):
        if self.selected_suggestion is not None:
            self._set_search_state("disabled")
            self.loading.show(f"Recherche dans {self._software_name()}…")
            self.load_hint.configure(
                text=f"Recherche progressive dans {self._software_name()}…",
                text_color=COLORS["electric"])
            self.on_search(self.selected_suggestion)

    def show_search_result(self, message, success=True, busy=False, pause_refresh=False):
        color = COLORS["accent"] if success else COLORS["amber"]
        self.load_hint.configure(text=message, text_color=color)
        self._set_search_state(
            "disabled" if busy else
            ("normal" if self.selected_suggestion is not None else "disabled"))
        self.refresh_button.configure(state="disabled" if busy or pause_refresh else "normal")
        if not busy:
            self.loading.hide()

    # ------------------------------------------------------------------
    # Rendu principal
    # ------------------------------------------------------------------
    def render(self, title, detail, status, status_color, suggestions,
               session_date="", session_detail="", cover_path=None):
        is_playing = "EN DIRECT" in status or status == "SERATO"
        self.current_label.configure(text=title)
        self.detail_label.configure(text=detail)
        self.home_track_label.configure(text=session_date or "Aucune session détectée")
        self.home_detail_label.configure(text=session_detail or
                                         "Choisis Serato DJ ou Traktor ci-dessus")
        self.status_label.configure(text=status, text_color=status_color)
        self._set_equalizer(is_playing)
        self._set_rec(is_playing)
        self._request_cover(cover_path, self.current_cover_label, 60)
        self._render_cards(suggestions)

    def _render_cards(self, suggestions):
        c = COLORS
        for child in self.cards.winfo_children():
            child.destroy()
        self._cards = []
        self._selected = None
        self.selected_suggestion = None
        self._set_search_state("disabled")
        self.load_hint.configure(
            text=f"Sélectionne un morceau pour le rechercher dans {self._software_name()}",
            text_color=c["muted"])
        if not suggestions:
            empty_message = (
                "Aucune session Traktor archivée."
                if self.software == "traktor" else
                "Pas encore de suggestion pour cette piste."
            )
            empty_recovery = (
                "Ferme Traktor après un set pour importer son historique."
                if self.software == "traktor" else
                "Joue quelques morceaux, puis actualise l'historique."
            )
            empty_frame = ctk.CTkFrame(self.cards, fg_color=c["surface"],
                                       corner_radius=RADIUS_CARD,
                                       border_width=1, border_color=c["border"])
            empty_frame.pack(fill="x", padx=6, pady=16)
            icon = tk.Canvas(empty_frame, width=48, height=48, bg=c["surface"],
                             highlightthickness=0, bd=0)
            icon.pack(pady=(18, 6))
            stroke = 2
            icon.create_oval(14, 14, 34, 34, outline=c["dim"], width=stroke)
            icon.create_line(30, 30, 40, 40, fill=c["dim"], width=stroke,
                             capstyle="round")
            ctk.CTkLabel(empty_frame, text=empty_message, text_color=c["text"],
                         font=(FONT_BOLD, 13), anchor="center").pack(pady=(0, 4))
            ctk.CTkLabel(empty_frame, text=empty_recovery, text_color=c["muted"],
                         font=(FONT, 11), anchor="center").pack(pady=(0, 18))
            return
        for rank, suggestion in enumerate(suggestions, 1):
            self._build_card(rank, suggestion)

    def _build_card(self, rank, suggestion):
        """Carte de suggestion : tranche de couleur du palier, pochette,
        informations, anneau de score animé, jauge LED de compatibilité puis
        pastilles tempo / tonalité / habitude."""
        c = COLORS
        tier = c[suggestion.category]
        tier_bg = c[f"{suggestion.category}_dark"]
        relation = {
            "même tonalité": "MÊME CLÉ",
            "relative majeure/mineure": "RELATIVE",
            "voisine Camelot (+1/-1)": "±1",
            "voisine élargie (+2/-2)": "±2",
            "sous-dominante (quarte)": "QUARTE",
            "dominante / tonique (quinte)": "QUINTE",
            "tonalité parallèle (même tonique)": "PARALLÈLE",
            "quinte/tonique avec changement de mode": "QUINTE ± MODE",
            "quarte avec changement de mode": "QUARTE ± MODE",
            "tonalité éloignée": "LOINTAINE",
        }.get(suggestion.key_relation, "CAMELOT")

        card = ctk.CTkFrame(self.cards, fg_color=c["surface"], corner_radius=RADIUS_CARD,
                            border_width=1, border_color=c["border"])
        card.pack(fill="x", padx=2, pady=4)
        self._cards.append((card, tier))

        # Micro-glow interne : frame imbriquée avec bordure subtile pour l'effet "depth"
        glow_frame = ctk.CTkFrame(card, fg_color="transparent", corner_radius=RADIUS_CARD - 1,
                                   border_width=1, border_color=c["glow_subtle"])
        glow_frame.place(relx=0, rely=0, relwidth=1, relheight=1)
        card._hm_glow = glow_frame

        # Tranche verticale à la couleur du palier (comme une voie de console) —
        # avec état glow pour survol/sélection.
        spine = ctk.CTkFrame(card, width=4, height=1, fg_color=tier, corner_radius=2)
        spine.pack(side="left", fill="y", padx=(11, 0), pady=14)
        card._hm_spine = spine
        card._hm_spine_tier = tier
        card._hm_rest = c["border"]
        content = ctk.CTkFrame(card, fg_color="transparent", corner_radius=0)
        content.pack(side="left", fill="both", expand=True)

        body = ctk.CTkFrame(content, fg_color="transparent", corner_radius=0)
        body.pack(fill="x", padx=12, pady=(11, 0))

        cover_label = ctk.CTkLabel(body, text="HM", width=56, height=56,
                                   fg_color=c["surface_2"], text_color=c["text"],
                                   corner_radius=RADIUS_THUMB, font=(FONT_BOLD, 12))
        cover_label.pack(side="left", padx=(0, 11), anchor="n")
        self._request_cover(suggestion.path, cover_label, 56)

        info = ctk.CTkFrame(body, fg_color="transparent", corner_radius=0)
        info.pack(side="left", fill="x", expand=True)

        head = ctk.CTkFrame(info, fg_color="transparent", corner_radius=0)
        head.pack(fill="x")
        rank_label = ctk.CTkLabel(head, text=f"{rank:02}", text_color=tier,
                                  font=(FONT_BOLD, 9), anchor="w", width=16)
        rank_label.pack(side="left")
        tier_label = ctk.CTkLabel(head, text=TIER_LABELS.get(suggestion.category, "").upper(),
                                  text_color=tier, font=(FONT_BOLD, 9), anchor="w")
        tier_label.pack(side="left", padx=(7, 0))

        title_label = ctk.CTkLabel(info, text=suggestion.title, text_color=c["text"],
                                   font=(FONT_BOLD, 13), anchor="w", justify="left",
                                   wraplength=225)
        title_label.pack(fill="x", pady=(4, 0))
        artist_label = ctk.CTkLabel(info, text=suggestion.artist or "Artiste non renseigné",
                                    text_color=c["muted"], font=(FONT, 10), anchor="w",
                                    justify="left", wraplength=225)
        artist_label.pack(fill="x")

        score_label = ctk.CTkLabel(body, text="0", width=56, height=56,
                                   image=self._score_ring(0, tier), compound="center",
                                   fg_color="transparent", text_color=tier,
                                   font=(FONT_BOLD, 13))
        score_label.pack(side="right", anchor="n", padx=(8, 0))

        meter = LedMeter(content, c["surface"], tier, segments=28, height=5)
        meter.pack(fill="x", padx=14, pady=(10, 0))
        meter.set(0)

        chips = []
        if suggestion.bpm:
            tempo = f"{suggestion.bpm:g} BPM"
            if suggestion.bpm_delta_pct is not None:
                tempo += f" · {suggestion.bpm_delta_pct:.1f}%"
            if suggestion.bpm_ratio != 1.0:
                tempo += " ×2" if suggestion.bpm_ratio == 2.0 else " ÷2"
            chips.append(("♪", tempo, c["surface_2"], c["text"]))
        if suggestion.camelot:
            chips.append(("◈", f"{suggestion.camelot} · {relation}",
                          c["surface_2"], c["text"]))
        elif suggestion.key:
            chips.append(("◈", suggestion.key, c["surface_2"], c["text"]))
        if suggestion.transition_count:
            chips.append(("↻", f"{suggestion.transition_count}× EN SET", tier_bg, c["text"]))
        else:
            chips.append(("+", "JAMAIS ENCHAÎNÉE", tier_bg, c["text"]))

        chip_canvas = tk.Canvas(content, height=26, bg=c["surface"], highlightthickness=0, bd=0)
        chip_canvas.pack(fill="x", padx=14, pady=(8, 12))

        def paint(_event=None, data=chips):
            try:
                width = chip_canvas.winfo_width()
            except tk.TclError:
                return
            if width <= 1:
                return
            chip_canvas.delete("all")
            self._paint_chips(chip_canvas, data, 2)

        chip_canvas.bind("<Configure>", paint)

        def select(_event=None, item=suggestion, selected=card, selected_tier=tier):
            self.reason_label.configure(text=item.reason, text_color=c["muted"])
            self.selected_suggestion = item
            self._set_search_state("normal")
            self.load_hint.configure(text=f"Prêt à chercher : {item.title}",
                                     text_color=c["text"])
            previous = self._selected
            self._selected = selected
            if previous is not None and previous is not selected:
                self._tween_card(previous, previous._hm_rest)
            self._tween_card(selected, selected_tier)
            self.load_hint.configure(
                text=f"Double-clique pour rechercher dans {self._software_name()}",
                text_color=c["muted"])

        def quick_search(_event=None, item=suggestion):
            answer = messagebox.askyesno(
                "Rechercher ce morceau ?",
                f"Lancer la recherche de « {item.title} » dans {self._software_name()} ?\n\n"
                "La piste ne sera pas chargée automatiquement : tu pourras vérifier le résultat "
                "puis choisir le deck.",
                parent=self.root)
            if answer:
                self.selected_suggestion = item
                self._set_search_state("disabled")
                self.on_search(item)

        card._hm_rest = c["border"]

        def enter(_event=None, frame=card):
            if frame is not self._selected:
                self._tween_card(frame, c["border_hover"])

        def leave(_event=None, frame=card):
            if frame is not self._selected:
                self._tween_card(frame, frame._hm_rest)

        for widget in (card, spine, content, body, cover_label, info, head, rank_label,
                       tier_label, title_label, artist_label, score_label, meter,
                       chip_canvas):
            widget.bind("<Button-1>", select, add="+")
            widget.bind("<Double-Button-1>", quick_search, add="+")
            widget.bind("<Enter>", enter, add="+")
            widget.bind("<Leave>", leave, add="+")

        # Anneau, chiffre et jauge montent ensemble depuis zéro.
        self._animate_card({"kind": "ring", "label": score_label, "meter": meter,
                            "color": tier, "from": 0.0, "to": float(suggestion.score),
                            "frame": 0, "frames": 18})

    def _tween_card(self, card, target, steps=7):
        """Transition douce du contour de carte (survol et sélection) + liseré glow sur la spine + micro-glow interne."""
        c = COLORS
        try:
            start = card.cget("border_color")
            if not isinstance(start, str) or not start.startswith("#"):
                card.configure(border_color=target)
                return
        except tk.TclError:
            return
        card._hm_tween = getattr(card, "_hm_tween", 0) + 1
        token = card._hm_tween

        # Get glow frame start color
        glow_start = c["border"]
        if hasattr(card, "_hm_glow"):
            try:
                glow_start = card._hm_glow.cget("border_color")
                if not isinstance(glow_start, str) or not glow_start.startswith("#"):
                    glow_start = c["border"]
            except tk.TclError:
                glow_start = c["border"]

        def step(index):
            if getattr(card, "_hm_tween", None) != token or not card.winfo_exists():
                return
            eased = 1 - (1 - index / steps) ** 3
            try:
                card.configure(border_color=_blend(start, target, eased))
                # Micro-glow interne animation
                if hasattr(card, "_hm_glow"):
                    glow_target = c["glow_strong"] if target == getattr(card, "_hm_spine_tier", None) else (
                        c["glow_subtle"] if target == c["border_hover"] else c["border"])
                    card._hm_glow.configure(border_color=_blend(glow_start, glow_target, eased))
                # Glow sur la spine : sélectionné = tier color, survol = orange vif, repos = border
                if hasattr(card, "_hm_spine"):
                    if target == getattr(card, "_hm_spine_tier", None):  # sélectionné
                        card._hm_spine.configure(fg_color=target)
                    elif target == c["border_hover"]:  # survol
                        card._hm_spine.configure(fg_color=_blend(c["accent"], c["surface"], 0.3))
                    else:  # repos
                        card._hm_spine.configure(fg_color=card._hm_spine_tier)
            except tk.TclError:
                return
            if index < steps:
                self.root.after(18, step, index + 1)
        step(1)

    # ------------------------------------------------------------------
    # Animations
    # ------------------------------------------------------------------
    def _animate_card(self, animation):
        """Programme une animation de carte (abandonnée si la carte disparaît)."""
        self.root.after(16, self._step_card_animation, animation)

    def _step_card_animation(self, animation):
        label = animation["label"]
        if not label.winfo_exists():
            return
        animation["frame"] += 1
        progress = min(1.0, animation["frame"] / animation["frames"])
        eased = 1 - (1 - progress) ** 3
        value = animation["from"] + (animation["to"] - animation["from"]) * eased
        try:
            label.configure(image=self._score_ring(value, animation["color"]),
                            text=f"{value:.0f}")
            animation["meter"].set(min(1.0, value / 100))
        except tk.TclError:
            return
        if progress < 1:
            self.root.after(16, self._step_card_animation, animation)