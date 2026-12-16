from __future__ import annotations

import io

import segno


def qr_svg(payload: str, *, scale: int = 6) -> str:
    """Render a QR code as a crisp inline SVG with no external dependencies."""

    qr = segno.make(payload, error="m")
    # Omit fixed pixel dimensions so CSS scales via viewBox instead of cropping edges.
    return qr.svg_inline(
        scale=scale,
        border=4,
        omitsize=True,
        dark="#15231d",
        light="#ffffff",
    )


def qr_terminal(payload: str) -> str:
    """Render a QR code with block characters for the command line."""

    buffer = io.StringIO()
    segno.make(payload, error="m").terminal(out=buffer, compact=True)
    return buffer.getvalue()
