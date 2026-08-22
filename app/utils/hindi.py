DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")

def normalize_digits(text: str) -> str:
    return text.translate(DEVANAGARI_DIGITS)
