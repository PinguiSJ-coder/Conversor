"""Núcleo de conversión de imágenes (sin interfaz gráfica).

Reglas de seguridad:
  * Nunca modifica, sobrescribe ni borra los archivos originales.
  * Nunca sobrescribe archivos existentes en el destino: si el nombre ya existe,
    agrega " (1)", " (2)", etc.
  * Si una imagen falla, no se pierde el resto del lote y no queda un archivo
    a medio escribir.
"""
from __future__ import annotations

import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterable, Optional

from PIL import Image, ImageOps

# Los archivos locales son de confianza: no limitar el tamaño de las imágenes.
Image.MAX_IMAGE_PIXELS = None

JFIF_EXTS = frozenset({".jfif"})
ALL_EXTS = frozenset(
    {".jfif", ".jpg", ".jpeg", ".jpe", ".png", ".bmp", ".gif", ".tif", ".tiff", ".webp"}
)

FORMATS = {
    "png": (".png", "PNG"),
    "jpeg": (".jpeg", "JPEG"),
}


@dataclass(frozen=True)
class Item:
    src: Path        # archivo de origen
    rel_dir: Path    # subcarpeta relativa dentro del destino ("." = directamente)


@dataclass
class Result:
    item: Item
    ok: bool
    dest: Optional[Path] = None
    error: str = ""
    skipped: bool = False   # cancelado antes de procesarse


# --------------------------------------------------------------------------- #
# Búsqueda de imágenes
# --------------------------------------------------------------------------- #
def scan(
    sources: Iterable[Path],
    recursive: bool,
    exts: frozenset[str],
    exclude_dir: Optional[Path] = None,
) -> list[Item]:
    """Devuelve la lista de imágenes a convertir (sin duplicados).

    * Carpeta  -> busca archivos con las extensiones indicadas.
    * Archivo  -> se incluye siempre (lo eligió el usuario a propósito).
    * exclude_dir: carpeta que se ignora (la carpeta de salida), para no volver
      a procesar imágenes ya convertidas.
    """
    items: list[Item] = []
    seen: set[str] = set()
    excl = _norm(exclude_dir) if exclude_dir else None

    def add(path: Path, rel: Path) -> None:
        key = _norm(path)
        if key not in seen:
            seen.add(key)
            items.append(Item(path, rel))

    for src in sources:
        src = Path(src)
        if src.is_file():
            add(src, Path("."))
        elif src.is_dir():
            _walk(src, src, recursive, exts, excl, add)
    items.sort(key=lambda i: (str(i.rel_dir).lower(), i.src.name.lower()))
    return items


def _norm(p: Path) -> str:
    return os.path.normcase(os.path.abspath(str(p)))


def _walk(root: Path, current: Path, recursive: bool, exts, excl, add) -> None:
    try:
        with os.scandir(current) as it:
            entries = list(it)
    except OSError:
        return
    for e in entries:
        try:
            if e.is_file(follow_symlinks=False):
                if os.path.splitext(e.name)[1].lower() in exts:
                    p = Path(e.path)
                    add(p, p.parent.relative_to(root))
            elif recursive and e.is_dir(follow_symlinks=False):
                if excl and _norm(Path(e.path)) == excl:
                    continue
                _walk(root, Path(e.path), recursive, exts, excl, add)
        except OSError:
            continue


# --------------------------------------------------------------------------- #
# Conversión
# --------------------------------------------------------------------------- #
def _open_unique(folder: Path, stem: str, ext: str):
    """Crea (en modo exclusivo) un archivo que NO exista todavía."""
    n = 0
    while True:
        name = f"{stem}{ext}" if n == 0 else f"{stem} ({n}){ext}"
        path = folder / name
        try:
            return path, open(path, "xb")  # 'x' = falla si ya existe
        except FileExistsError:
            n += 1


def convert_one(item: Item, out_root: Path, fmt: str, quality: int) -> Result:
    ext, pil_fmt = FORMATS[fmt]
    dest_path: Optional[Path] = None
    fh = None
    try:
        dest_dir = out_root / item.rel_dir
        dest_dir.mkdir(parents=True, exist_ok=True)

        with Image.open(item.src) as im:
            im.load()
            im = ImageOps.exif_transpose(im)  # respeta la rotación de la cámara
            icc = im.info.get("icc_profile")
            try:
                exif = im.getexif().tobytes()
            except Exception:
                exif = b""

            if fmt == "jpeg":
                im = _to_jpeg_mode(im)
                opts = dict(quality=quality, subsampling=0, optimize=True)
            else:
                if im.mode not in ("1", "L", "LA", "P", "RGB", "RGBA", "I", "I;16"):
                    im = im.convert("RGBA" if "A" in im.getbands() else "RGB")
                opts = dict(optimize=False, compress_level=6)

            if icc:
                opts["icc_profile"] = icc
            if exif:
                opts["exif"] = exif

            dest_path, fh = _open_unique(dest_dir, item.src.stem, ext)
            im.save(fh, format=pil_fmt, **opts)

        fh.close()
        fh = None
        if dest_path.stat().st_size == 0:
            raise OSError("el archivo resultante quedó vacío")
        return Result(item, True, dest_path)

    except Exception as exc:  # noqa: BLE001 - queremos capturar todo por imagen
        if fh is not None:
            try:
                fh.close()
            except Exception:
                pass
        if dest_path is not None:  # borrar SOLO el archivo parcial que creamos
            try:
                dest_path.unlink()
            except OSError:
                pass
        return Result(item, False, error=_friendly_error(exc))


def _to_jpeg_mode(im: Image.Image) -> Image.Image:
    has_alpha = im.mode in ("RGBA", "LA", "PA") or (
        im.mode == "P" and "transparency" in im.info
    )
    if has_alpha:  # JPEG no admite transparencia: se compone sobre blanco
        rgba = im.convert("RGBA")
        bg = Image.new("RGB", rgba.size, (255, 255, 255))
        bg.paste(rgba, mask=rgba.getchannel("A"))
        return bg
    if im.mode in ("RGB", "L"):
        return im
    return im.convert("RGB")


def _friendly_error(exc: Exception) -> str:
    name = type(exc).__name__
    if name == "UnidentifiedImageError":
        return "no es una imagen válida o está dañada"
    if isinstance(exc, PermissionError):
        return "sin permisos para leer/escribir"
    if isinstance(exc, FileNotFoundError):
        return "el archivo ya no existe"
    if isinstance(exc, OSError) and getattr(exc, "errno", None) == 28:
        return "no hay espacio en disco"
    return f"{name}: {exc}"


def run_batch(
    items: list[Item],
    out_root: Path,
    fmt: str,
    quality: int,
    cancel: threading.Event,
    on_result: Callable[[int, int, Result], None],
    workers: Optional[int] = None,
) -> None:
    """Convierte todo el lote en paralelo. Llama on_result(hechos, total, resultado)."""
    total = len(items)
    workers = workers or max(2, min(8, (os.cpu_count() or 2)))

    def task(it: Item) -> Result:
        if cancel.is_set():
            return Result(it, False, skipped=True)
        return convert_one(it, out_root, fmt, quality)

    done = 0
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(task, it) for it in items]
        for fut in as_completed(futures):
            done += 1
            on_result(done, total, fut.result())


def write_error_log(out_root: Path, errors: list[Result]) -> Optional[Path]:
    if not errors:
        return None
    try:
        path = out_root / f"errores_{time.strftime('%Y%m%d_%H%M%S')}.txt"
        with open(path, "w", encoding="utf-8") as f:
            f.write("Archivos que no pudieron convertirse:\n\n")
            for r in errors:
                f.write(f"{r.item.src}\n    -> {r.error}\n")
        return path
    except OSError:
        return None
