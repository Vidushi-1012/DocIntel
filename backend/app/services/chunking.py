from dataclasses import dataclass


@dataclass
class TextChunk:
    page_number: int
    chunk_index: int
    content: str


def chunk_pages(pages: list, target_chars: int = 900, overlap_chars: int = 140) -> list[TextChunk]:
    chunks: list[TextChunk] = []
    for page in pages:
        text = " ".join((page.text or "").split())
        if not text:
            continue
        start = 0
        chunk_index = 0
        length = len(text)
        while start < length:
            end = min(start + target_chars, length)
            if end < length:
                space = text.rfind(" ", start + target_chars // 2, end)
                if space > start:
                    end = space
            piece = text[start:end].strip()
            if piece:
                chunks.append(TextChunk(page.page_number, chunk_index, piece))
                chunk_index += 1
            if end >= length:
                break
            start = max(end - overlap_chars, start + 1)
    return chunks
