"""Drobnosti českého pravopisu pro věty, které aplikace skládá z čísel a názvů."""

import unicodedata

# číslovky, před kterými je „ze“: dvou, tří, čtyř, šesti, sedmi, dvanácti… i „ze sta“
_ZE_UNITS = {2, 3, 4, 6, 7, 12, 13, 14, 16, 17}


def ze(n: int) -> str:
    """„ze 4“, „z 8“, „ze 24“ – předložka podle toho, jak se číslo čte."""
    n = int(n)
    first = n if n < 20 else n // 10 if n < 100 else n // 100 if n < 1000 else 0
    if n < 20:
        vocal = n in _ZE_UNITS
    elif n < 100:
        vocal = first in (2, 3, 4, 6, 7)             # dvaceti, třiceti, čtyřiceti, šedesáti…
    else:
        vocal = first in (1, 2, 3, 4, 6, 7)          # sta, dvou set, tří set…
    return f"{'ze' if vocal else 'z'} {n}"


def maly_zacatek(name: str) -> str:
    """
    Název do věty: „Výška výskoku“ → „výška výskoku“, ale „Dynamic Strength Index“, „RSI“
    a zkratky s velkým písmenem uvnitř („VO2max“) zůstanou.
    """
    words = name.split()
    if not words or any(c.isupper() for c in words[0][1:]) or (
            len(words) > 1 and words[1][:1].isupper()):
        return name
    return name[0].lower() + name[1:]


# písmena, která mají v abecedě vlastní místo za svým základem (ostatní čárky a háčky ne)
_VLASTNI = {"č": "c~", "ř": "r~", "š": "s~", "ž": "z~"}


def abecedne(text: str) -> str:
    """Klíč řazení podle české abecedy: Čermák za Cyrilem, Chalupa za Hrubým, Žák poslední."""
    letters = "".join(_VLASTNI.get(c, c) for c in str(text).lower().replace("ch", "h~"))
    return "".join(c for c in unicodedata.normalize("NFKD", letters)
                   if not unicodedata.combining(c))


DNY = ("pondělí", "úterý", "středa", "čtvrtek", "pátek", "sobota", "neděle")


def datum(day) -> str:
    """„24. 12. 2026“"""
    return f"{day.day}. {day.month}. {day.year}"


def datum_s_dnem(day) -> str:
    """„čtvrtek 24. 12. 2026“ – na první pohled je vidět, jestli den sedí."""
    return f"{DNY[day.weekday()]} {datum(day)}"
