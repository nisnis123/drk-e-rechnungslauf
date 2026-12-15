"""Shared greeting and closing for default correspondence with external recipients."""


def formal_letter(*paragraphs: str, sender: str | None = None) -> str:
    closing = f'Mit freundlichen Grüßen\n{sender}' if sender else 'Mit freundlichen Grüßen'
    return '\n\n'.join(('Sehr geehrte Damen und Herren,', *paragraphs, closing))
