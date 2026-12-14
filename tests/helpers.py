import numpy as np
from PIL import Image

from highlightreel.strip import CYAN, EVENT_COLORS, MAGENTA, SEQ_COLORS

EVENT_TO_RGB = {v: k for k, v in EVENT_COLORS.items()}


def strip_colors(seq: int, event: str):
    return [MAGENTA, CYAN, SEQ_COLORS[seq], EVENT_TO_RGB[event]]


def draw_strip(img: np.ndarray, x: int, y: int, cell: int, seq: int, event: str, level=255):
    for i, rgb in enumerate(strip_colors(seq, event)):
        img[y:y + cell, x + i * cell:x + (i + 1) * cell] = np.array(rgb) * level
    return img


def busy_background(h=120, w=320, seed=1):
    """Game-like noise, including stray magenta-ish and cyan-ish pixels."""
    rng = np.random.default_rng(seed)
    img = rng.integers(0, 256, (h, w, 3), dtype=np.uint8)
    img[5:7, 200:260] = (255, 0, 255)      # a magenta line with no cyan after it
    return img


def scaled(img: np.ndarray, factor: float) -> np.ndarray:
    """Resize with bilinear filtering: fractional cell sizes and soft edges, like UI scaling."""
    h, w = img.shape[:2]
    pil = Image.fromarray(img).resize((round(w * factor), round(h * factor)), Image.BILINEAR)
    return np.asarray(pil)
