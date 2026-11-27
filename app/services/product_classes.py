"""Controlled product classes for opportunities relevant to the company."""

PRODUCT_CLASSES = (
    "Medicamentos",
    "Materiais médicos e hospitalares",
    "Materiais de consumo para saúde",
    "Suplementação",
    "Multicategoria",
    "Não identificada",
)


def normalize_product_class(value, object_text=""):
    """Map free-form AI or legacy values to the controlled class vocabulary."""
    import unicodedata

    def fold(text):
        text = unicodedata.normalize("NFKD", str(text or "").casefold())
        return "".join(char for char in text if not unicodedata.combining(char))

    raw = fold(value)
    text = fold(f"{value or ''} {object_text or ''}")
    if "multi" in raw:
        return "Multicategoria"

    groups = {
        "Medicamentos": ("medicamento", "farmaco", "remedio"),
        "Materiais médicos e hospitalares": ("material medico", "material hospitalar", "material cirurgico", "artigo medico"),
        "Materiais de consumo para saúde": ("material de consumo", "consumo para saude", "insumo", "descartavel", "seringa", "luva", "gaze"),
        "Suplementação": ("suplemento", "suplementacao"),
    }
    matches = [label for label, terms in groups.items() if any(term in text for term in terms)]
    if len(matches) > 1:
        return "Multicategoria"
    if len(matches) == 1:
        return matches[0]
    return "Não identificada"
