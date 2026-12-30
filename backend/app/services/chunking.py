from dataclasses import dataclass


@dataclass
class TextChunk:
    page_number: int
    chunk_index: int
    content: str


def _line_units(text: str, target_chars: int) -> list[str]:
    """Split page text into line-sized units without collapsing table rows."""
    units: list[str] = []
    for raw_line in (text or "").splitlines():
        line = " ".join(raw_line.split())
        if not line:
            continue
        if len(line) <= target_chars:
            units.append(line)
            continue
        # Very long single line: wrap at word boundaries.
        current = ""
        for word in line.split(" "):
            candidate = f"{current} {word}".strip()
            if current and len(candidate) > target_chars:
                units.append(current)
                current = word
            else:
                current = candidate
        if current:
            units.append(current)
    return units


def chunk_pages(pages: list, target_chars: int = 1200, overlap_chars: int = 160) -> list[TextChunk]:
    """Chunk each page on line boundaries so tables, totals and tax summaries stay intact.

    Consecutive chunks overlap by whole trailing lines (up to ``overlap_chars``)
    rather than cutting through a number or label. The totals block at the end
    of an invoice is therefore never separated mid-row from its headings.
    """
    chunks: list[TextChunk] = []
    for page in pages:
        units = _line_units(page.text or "", target_chars)
        if not units:
            continue
        index = 0
        chunk_index = 0
        while index < len(units):
            piece: list[str] = []
            length = 0
            cursor = index
            while cursor < len(units):
                unit = units[cursor]
                addition = len(unit) + (1 if piece else 0)
                if piece and length + addition > target_chars:
                    break
                piece.append(unit)
                length += addition
                cursor += 1
            content = "\n".join(piece)
            if content.strip():
                chunks.append(TextChunk(page.page_number, chunk_index, content))
                chunk_index += 1
            if cursor >= len(units):
                break
            overlap: list[str] = []
            overlap_len = 0
            for unit in reversed(piece):
                addition = len(unit) + (1 if overlap else 0)
                if overlap and overlap_len + addition > overlap_chars:
                    break
                overlap.insert(0, unit)
                overlap_len += addition
            next_index = cursor - len(overlap) if overlap else cursor
            index = next_index if next_index > index else cursor
    return chunks
