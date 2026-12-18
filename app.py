"""Conversor de Imágenes - JFIF a PNG / JPEG (conversión masiva)."""
from __future__ import annotations

import os
import queue
import subprocess
import sys
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import core

APP_NAME = "Conversor de Imágenes"
MAX_LIST_ROWS = 2000  # filas visibles en la lista (el lote real no tiene límite)

BG = "#f3f4f6"
CARD = "#ffffff"
ACCENT = "#2563eb"
ACCENT_HOVER = "#1d4ed8"
DISABLED = "#9ca3af"
TEXT = "#111827"
MUTED = "#6b7280"
GREEN = "#15803d"
RED = "#b91c1c"
FONT = ("Segoe UI", 10)
FONT_B = ("Segoe UI", 10, "bold")
FONT_T = ("Segoe UI", 18, "bold")


def resource_path(name: str) -> str:
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, name)


def enable_dpi_awareness() -> None:
    if sys.platform == "win32":
        try:
            import ctypes

            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass


class FlatButton(tk.Button):
    """Botón plano con efecto hover."""

    def __init__(self, master, text, command, primary=False, **kw):
        self.primary = primary
        self._bg = ACCENT if primary else "#e5e7eb"
        self._bg_h = ACCENT_HOVER if primary else "#d1d5db"
        self._fg = "white" if primary else TEXT
        super().__init__(
            master, text=text, command=command, bg=self._bg, fg=self._fg,
            activebackground=self._bg_h, activeforeground=self._fg,
            relief="flat", bd=0, cursor="hand2", font=FONT_B if primary else FONT,
            padx=14, pady=7, disabledforeground=DISABLED, **kw,
        )
        self.bind("<Enter>", lambda e: self["state"] == "normal" and self.config(bg=self._bg_h))
        self.bind("<Leave>", lambda e: self.config(bg=self._bg))


class App(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title(APP_NAME)
        s = self.winfo_fpixels("1i") / 96.0
        self.geometry(f"{int(780 * s)}x{int(780 * s)}")
        self.minsize(int(700 * s), int(700 * s))
        self.configure(bg=BG)
        try:
            self.iconbitmap(resource_path("icono.ico"))
        except Exception:
            pass

        self.sources: list[Path] = []
        self.items: list[core.Item] = []
        self.running = False
        self.cancel_evt = threading.Event()
        self.q: queue.Queue = queue.Queue()
        self.out_user_edited = False
        self.last_out: Path | None = None

        self.fmt = tk.StringVar(value="png")
        self.quality = tk.StringVar(value="95")
        self.recursive = tk.BooleanVar(value=True)
        self.allfmt = tk.BooleanVar(value=False)
        self.outdir = tk.StringVar()

        self._style()
        self._build()
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self._update_format_ui()
        self._refresh_count()

    # ------------------------------------------------------------------ UI --
    def _style(self) -> None:
        st = ttk.Style(self)
        try:
            st.theme_use("clam")  # permite colores propios en todas las plataformas
        except tk.TclError:
            pass
        st.configure("TLabel", background=CARD, foreground=TEXT, font=FONT)
        st.configure("TCheckbutton", background=CARD, font=FONT)
        st.configure("TRadiobutton", background=CARD, font=FONT)
        st.configure("TCombobox", font=FONT)
        st.configure("Bar.Horizontal.TProgressbar", thickness=16, background=ACCENT,
                     troughcolor="#e5e7eb", bordercolor="#e5e7eb", lightcolor=ACCENT, darkcolor=ACCENT)

    def _card(self, title: str) -> tk.Frame:
        outer = tk.Frame(self, bg=BG)
        outer.pack(fill="x", padx=18, pady=(0, 10))
        card = tk.Frame(outer, bg=CARD, padx=14, pady=10, highlightthickness=1,
                        highlightbackground="#e5e7eb")
        card.pack(fill="x")
        tk.Label(card, text=title, bg=CARD, fg=TEXT, font=FONT_B).pack(anchor="w", pady=(0, 6))
        return card

    def _build(self) -> None:
        head = tk.Frame(self, bg=BG)
        head.pack(fill="x", padx=18, pady=(16, 10))
        tk.Label(head, text="Conversor de imágenes", bg=BG, fg=TEXT, font=FONT_T).pack(anchor="w")
        tk.Label(head, text="Convertí cientos de imágenes .jfif a PNG o JPEG en un solo paso. "
                            "Tus originales nunca se tocan.",
                 bg=BG, fg=MUTED, font=FONT).pack(anchor="w")

        # 1. Imágenes
        c1 = self._card("1. Imágenes a convertir")
        row = tk.Frame(c1, bg=CARD)
        row.pack(fill="x")
        self.btn_folder = FlatButton(row, "📁  Agregar carpeta", self.add_folder, primary=True)
        self.btn_folder.pack(side="left")
        self.btn_files = FlatButton(row, "🖼  Agregar archivos", self.add_files)
        self.btn_files.pack(side="left", padx=8)
        self.btn_clear = FlatButton(row, "Limpiar lista", self.clear)
        self.btn_clear.pack(side="left")

        opts = tk.Frame(c1, bg=CARD)
        opts.pack(fill="x", pady=(8, 0))
        self.chk_rec = ttk.Checkbutton(opts, text="Incluir subcarpetas", variable=self.recursive,
                                       command=self.rescan)
        self.chk_rec.pack(side="left")
        self.chk_all = ttk.Checkbutton(opts, text="Detectar también JPG, PNG, WEBP, BMP, TIFF y GIF",
                                       variable=self.allfmt, command=self.rescan)
        self.chk_all.pack(side="left", padx=16)

        lf = tk.Frame(c1, bg=CARD)
        lf.pack(fill="x", pady=(8, 0))
        self.listbox = tk.Listbox(lf, height=8, font=("Segoe UI", 9), activestyle="none",
                                  relief="flat", highlightthickness=1,
                                  highlightbackground="#d1d5db", selectmode="extended")
        sb = ttk.Scrollbar(lf, orient="vertical", command=self.listbox.yview)
        self.listbox.config(yscrollcommand=sb.set)
        self.listbox.pack(side="left", fill="x", expand=True)
        sb.pack(side="right", fill="y")

        self.lbl_count = tk.Label(c1, text="", bg=CARD, font=FONT_B, anchor="w")
        self.lbl_count.pack(fill="x", pady=(8, 0))

        # 2. Formato
        c2 = self._card("2. Formato de salida")
        fr = tk.Frame(c2, bg=CARD)
        fr.pack(fill="x")
        self.rb_png = ttk.Radiobutton(fr, text="PNG (sin pérdida)", value="png",
                                      variable=self.fmt, command=self._update_format_ui)
        self.rb_png.pack(side="left")
        self.rb_jpg = ttk.Radiobutton(fr, text="JPEG", value="jpeg",
                                      variable=self.fmt, command=self._update_format_ui)
        self.rb_jpg.pack(side="left", padx=16)
        self.lbl_q = ttk.Label(fr, text="Calidad:")
        self.lbl_q.pack(side="left", padx=(16, 4))
        self.cmb_q = ttk.Combobox(fr, textvariable=self.quality, width=5, state="readonly",
                                  values=[str(v) for v in range(95, 101)])
        self.cmb_q.pack(side="left")
        self.lbl_q2 = ttk.Label(fr, text="%  (95 o más, tamaño original)")
        self.lbl_q2.pack(side="left", padx=4)

        # 3. Destino
        c3 = self._card("3. Carpeta de destino")
        dr = tk.Frame(c3, bg=CARD)
        dr.pack(fill="x")
        self.ent_out = ttk.Entry(dr, textvariable=self.outdir, font=FONT)
        self.ent_out.pack(side="left", fill="x", expand=True, ipady=3)
        self.ent_out.bind("<Key>", lambda e: setattr(self, "out_user_edited", True))
        self.btn_out = FlatButton(dr, "Examinar…", self.choose_out)
        self.btn_out.pack(side="left", padx=(8, 0))
        tk.Label(c3, text="Si no existe, se crea automáticamente. Los nombres se mantienen; "
                          "solo cambia la extensión.", bg=CARD, fg=MUTED,
                 font=("Segoe UI", 9)).pack(anchor="w", pady=(6, 0))

        # Acción + progreso
        act = tk.Frame(self, bg=BG)
        act.pack(fill="x", padx=18, pady=(0, 6))
        self.btn_go = FlatButton(act, "▶  Convertir", self.start, primary=True)
        self.btn_go.pack(side="left")
        self.btn_cancel = FlatButton(act, "Cancelar", self.cancel)
        self.btn_cancel.pack(side="left", padx=8)
        self.btn_cancel.config(state="disabled")
        self.btn_open = FlatButton(act, "Abrir carpeta de salida", self.open_out)
        self.btn_open.pack(side="right")
        self.btn_open.config(state="disabled")

        self.bar = ttk.Progressbar(self, style="Bar.Horizontal.TProgressbar", mode="determinate")
        self.bar.pack(fill="x", padx=18, pady=(2, 4))
        self.lbl_status = tk.Label(self, text="Listo.", bg=BG, fg=MUTED, font=FONT, anchor="w")
        self.lbl_status.pack(fill="x", padx=18)

        lg = tk.Frame(self, bg=BG)
        lg.pack(fill="both", expand=True, padx=18, pady=(6, 14))
        self.log = tk.Text(lg, height=5, font=("Consolas", 9), relief="flat", state="disabled",
                           highlightthickness=1, highlightbackground="#d1d5db", wrap="none")
        lsb = ttk.Scrollbar(lg, orient="vertical", command=self.log.yview)
        self.log.config(yscrollcommand=lsb.set)
        self.log.pack(side="left", fill="both", expand=True)
        lsb.pack(side="right", fill="y")
        self.log.tag_config("err", foreground=RED)
        self.log.tag_config("ok", foreground=GREEN)

    # ------------------------------------------------------- source handling --
    def add_folder(self) -> None:
        d = filedialog.askdirectory(title="Elegí una carpeta con imágenes")
        if d:
            self._add_sources([Path(d)])

    def add_files(self) -> None:
        files = filedialog.askopenfilenames(
            title="Elegí imágenes",
            filetypes=[("Imágenes JFIF", "*.jfif"),
                       ("Todas las imágenes", "*.jfif *.jpg *.jpeg *.png *.bmp *.gif *.tif *.tiff *.webp"),
                       ("Todos los archivos", "*.*")])
        if files:
            self._add_sources([Path(f) for f in files])

    def _add_sources(self, new: list[Path]) -> None:
        first = not self.sources
        for p in new:
            if p not in self.sources:
                self.sources.append(p)
        if first and not self.out_user_edited and new:
            base = new[0] if new[0].is_dir() else new[0].parent
            self.outdir.set(str(base / "Convertidas"))
        self.rescan()

    def clear(self) -> None:
        if self.running:
            return
        self.sources.clear()
        self.rescan()

    def rescan(self) -> None:
        if self.running:
            return
        self.config(cursor="watch")
        self.update_idletasks()
        exts = core.ALL_EXTS if self.allfmt.get() else core.JFIF_EXTS
        out = Path(self.outdir.get()) if self.outdir.get().strip() else None
        self.items = core.scan(self.sources, self.recursive.get(), exts, exclude_dir=out)
        self.config(cursor="")
        self._refresh_list()
        self._refresh_count()

    def _refresh_list(self) -> None:
        self.listbox.delete(0, "end")
        for it in self.items[:MAX_LIST_ROWS]:
            rel = it.src.name if str(it.rel_dir) == "." else str(it.rel_dir / it.src.name)
            self.listbox.insert("end", rel)
        extra = len(self.items) - MAX_LIST_ROWS
        if extra > 0:
            self.listbox.insert("end", f"… y {extra} imágenes más")

    def _refresh_count(self) -> None:
        n = len(self.items)
        if n:
            self.lbl_count.config(text=f"✔  {n} imagen{'es' if n != 1 else ''} lista{'s' if n != 1 else ''} para convertir",
                                  fg=GREEN)
        elif self.sources:
            self.lbl_count.config(text="No se encontraron imágenes en la selección. "
                                       "Probá activar «Incluir subcarpetas» o la detección de otros formatos.",
                                  fg=RED, wraplength=680, justify="left")
        else:
            self.lbl_count.config(text="Todavía no agregaste imágenes.", fg=MUTED)

    def _update_format_ui(self) -> None:
        state = "readonly" if self.fmt.get() == "jpeg" else "disabled"
        self.cmb_q.config(state=state)
        fg = TEXT if state == "readonly" else DISABLED
        for w in (self.lbl_q, self.lbl_q2):
            w.config(foreground=fg)

    def choose_out(self) -> None:
        d = filedialog.askdirectory(title="Elegí la carpeta de destino")
        if d:
            self.out_user_edited = True
            self.outdir.set(str(Path(d)))
            self.rescan()

    # ----------------------------------------------------------- conversion --
    def _set_running(self, running: bool) -> None:
        self.running = running
        busy = "disabled" if running else "normal"
        for w in (self.btn_folder, self.btn_files, self.btn_clear, self.btn_go, self.btn_out):
            w.config(state=busy)
        for w in (self.chk_rec, self.chk_all, self.rb_png, self.rb_jpg, self.ent_out):
            w.config(state="disabled" if running else "normal")
        self.btn_cancel.config(state="normal" if running else "disabled")
        if running:
            self.cmb_q.config(state="disabled")
        else:
            self._update_format_ui()

    def start(self) -> None:
        if self.running:
            return
        if not self.items:
            messagebox.showwarning(APP_NAME, "Primero agregá una carpeta o archivos con imágenes.")
            return
        out_txt = self.outdir.get().strip()
        if not out_txt:
            messagebox.showwarning(APP_NAME, "Elegí una carpeta de destino.")
            return
        out = Path(out_txt)
        try:
            out.mkdir(parents=True, exist_ok=True)
            probe = out / ".escritura_test"
            probe.write_bytes(b"x")
            probe.unlink()
        except OSError as e:
            messagebox.showerror(APP_NAME, f"No se puede escribir en la carpeta de destino:\n{e}")
            return

        fmt = self.fmt.get()
        quality = int(self.quality.get())
        self.last_out = out
        self.cancel_evt.clear()
        self._clear_log()
        self.bar.config(maximum=len(self.items), value=0)
        self.n_ok = self.n_err = self.n_skip = 0
        self.errors: list[core.Result] = []
        self.t0 = time.time()
        self.btn_open.config(state="disabled")
        self._set_running(True)
        self._status(f"Procesando 0 de {len(self.items)}…")

        threading.Thread(target=self._worker, args=(list(self.items), out, fmt, quality),
                         daemon=True).start()
        self.after(50, self._poll)

    def _worker(self, items, out, fmt, quality) -> None:
        try:
            core.run_batch(items, out, fmt, quality, self.cancel_evt,
                           lambda d, t, r: self.q.put(("p", d, t, r)))
        except Exception as e:  # noqa: BLE001
            self.q.put(("fatal", str(e)))
        self.q.put(("end",))

    def _poll(self) -> None:
        processed = 0
        try:
            while processed < 400:
                msg = self.q.get_nowait()
                processed += 1
                if msg[0] == "p":
                    self._on_result(*msg[1:])
                elif msg[0] == "fatal":
                    self._log(f"Error inesperado: {msg[1]}\n", "err")
                elif msg[0] == "end":
                    self._finish()
                    return
        except queue.Empty:
            pass
        if self.running:
            self.after(50, self._poll)

    def _on_result(self, done: int, total: int, r: core.Result) -> None:
        if r.skipped:
            self.n_skip += 1
        elif r.ok:
            self.n_ok += 1
        else:
            self.n_err += 1
            self.errors.append(r)
            self._log(f"✖ {r.item.src.name}: {r.error}\n", "err")
        self.bar["value"] = done
        self._status(f"Procesando {done} de {total}   ·   correctas: {self.n_ok}   ·   con error: {self.n_err}")

    def _finish(self) -> None:
        self._set_running(False)
        self.btn_open.config(state="normal")
        secs = time.time() - self.t0
        cancelled = self.cancel_evt.is_set()
        log_path = core.write_error_log(self.last_out, self.errors) if self.errors else None

        lines = [f"Convertidas correctamente: {self.n_ok}",
                 f"No se pudieron convertir: {self.n_err}"]
        if self.n_skip:
            lines.append(f"Sin procesar (cancelado): {self.n_skip}")
        lines.append(f"Tiempo: {secs:.1f} s")
        lines.append(f"\nCarpeta de salida:\n{self.last_out}")
        if log_path:
            lines.append(f"\nDetalle de errores guardado en:\n{log_path.name}")
        summary = "\n".join(lines)

        head = "Proceso cancelado" if cancelled else "Conversión finalizada"
        self._status(f"{head}: {self.n_ok} correctas, {self.n_err} con error, en {secs:.1f} s.")
        self._log(f"\n{head}\n{summary}\n", "ok" if not self.n_err else None)
        (messagebox.showwarning if self.n_err else messagebox.showinfo)(APP_NAME, f"{head}\n\n{summary}")

    def cancel(self) -> None:
        if self.running:
            self.cancel_evt.set()
            self._status("Cancelando… terminando las imágenes en curso.")
            self.btn_cancel.config(state="disabled")

    def open_out(self) -> None:
        if self.last_out and self.last_out.exists():
            if sys.platform == "win32":
                os.startfile(str(self.last_out))  # noqa: S606
            elif sys.platform == "darwin":
                subprocess.Popen(["open", str(self.last_out)])
            else:
                subprocess.Popen(["xdg-open", str(self.last_out)])

    # -------------------------------------------------------------- helpers --
    def _status(self, text: str) -> None:
        self.lbl_status.config(text=text)

    def _log(self, text: str, tag: str | None = None) -> None:
        self.log.config(state="normal")
        self.log.insert("end", text, tag) if tag else self.log.insert("end", text)
        self.log.see("end")
        self.log.config(state="disabled")

    def _clear_log(self) -> None:
        self.log.config(state="normal")
        self.log.delete("1.0", "end")
        self.log.config(state="disabled")

    def _on_close(self) -> None:
        if self.running:
            if not messagebox.askyesno(APP_NAME, "Hay una conversión en curso. ¿Cancelar y salir?"):
                return
            self.cancel_evt.set()
        self.destroy()


def main() -> None:
    enable_dpi_awareness()
    App().mainloop()


if __name__ == "__main__":
    main()
