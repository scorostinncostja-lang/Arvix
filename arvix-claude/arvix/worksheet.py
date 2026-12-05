"""A4 practice sheets. Cairo embeds the selected system font for Cyrillic."""
import ctypes as c
from ctypes.util import find_library
from pathlib import Path
from tempfile import TemporaryDirectory
from textwrap import wrap

SCHEMA = {
    "type": "object",
    "properties": {"exercises": {"type": "array", "minItems": 1, "maxItems": 5,
                                 "items": {"type": "string", "maxLength": 700}}},
    "required": ["exercises"], "additionalProperties": False,
}


def render(title: str, exercises: list[str]) -> bytes:
    if not isinstance(exercises, list) or not 1 <= len(exercises) <= 5:
        raise ValueError("Нужно от одного до пяти заданий")
    if any(not isinstance(item, str) or not item.strip() or len(item) > 700 for item in exercises):
        raise ValueError("Некорректное условие задания")
    lib = c.CDLL(find_library("cairo") or "libcairo.so.2")
    ptr, num = c.c_void_p, c.c_double
    signatures = {
        "pdf_surface_create": (ptr, [c.c_char_p, num, num]), "create": (ptr, [ptr]),
        "select_font_face": (None, [ptr, c.c_char_p, c.c_int, c.c_int]),
        "set_font_size": (None, [ptr, num]), "move_to": (None, [ptr, num, num]),
        "show_text": (None, [ptr, c.c_char_p]), "line_to": (None, [ptr, num, num]),
        "set_source_rgb": (None, [ptr, num, num, num]), "stroke": (None, [ptr]),
        "show_page": (None, [ptr]), "surface_finish": (None, [ptr]),
        "surface_status": (c.c_int, [ptr]), "status": (c.c_int, [ptr]),
        "destroy": (None, [ptr]), "surface_destroy": (None, [ptr]),
    }
    for name, (result_type, args) in signatures.items():
        function = getattr(lib, "cairo_" + name)
        function.restype, function.argtypes = result_type, args
    with TemporaryDirectory() as folder:
        path = Path(folder) / "worksheet.pdf"
        surface = lib.cairo_pdf_surface_create(bytes(path), 595, 842)
        ctx = lib.cairo_create(surface)
        try:
            lib.cairo_select_font_face(ctx, b"DejaVu Sans Mono", 0, 0)
            for index, exercise in enumerate(exercises, 1):
                lib.cairo_set_source_rgb(ctx, 0, 0, 0)
                lib.cairo_set_font_size(ctx, 12)
                y = 52
                for field in (title[:160], f"Задание {index} из {len(exercises)}", exercise, "Моя попытка"):
                    for line in wrap(field, width=62):
                        lib.cairo_move_to(ctx, 48, y)
                        lib.cairo_show_text(ctx, line.encode())
                        y += 18
                    y += 14
                lib.cairo_set_source_rgb(ctx, 0.8, 0.8, 0.8)
                for baseline in range(y + 12, 791, 28):
                    lib.cairo_move_to(ctx, 48, baseline)
                    lib.cairo_line_to(ctx, 547, baseline)
                lib.cairo_stroke(ctx)
                lib.cairo_show_page(ctx)
            lib.cairo_surface_finish(surface)
            if lib.cairo_status(ctx) or lib.cairo_surface_status(surface):
                raise OSError("Не удалось записать PDF")
        finally:
            lib.cairo_destroy(ctx)
            lib.cairo_surface_destroy(surface)
        return path.read_bytes()
