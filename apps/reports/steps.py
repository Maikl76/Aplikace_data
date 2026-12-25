"""Kroky nastavení umělé inteligence ve zprávách."""

from apps.core.steps import step


def ai_steps(*, llm_enabled: bool, models_available, server_error: str, styles, examples,
             stats: dict, test_set, info: dict | None = None) -> list[dict]:
    custom = sum(1 for s in styles if s["custom"])
    examples, test_set = list(examples), list(test_set)
    info = info or {}
    if info.get("blocked"):
        model_text = info["blocked"]
    elif not llm_enabled:
        model_text = "Jazykový model je vypnutý (LLM_ENABLED); texty se skládají z výsledků."
    elif server_error:
        model_text = server_error
    else:
        model_text = f"{len(models_available)} modelů na serveru."
        if info.get("remote"):
            model_text = (f"Cloudový model ({info.get('host')}), jen zkušební provoz se "
                          f"smyšlenými daty; " + model_text)
    return [
        step(1, "Model běží", llm_enabled and bool(models_available) and not info.get("blocked"),
             model_text, url="?tab=modely", button="Modely"),
        step(2, "Pokyny pro model", custom > 0,
             (f"{custom} vlastních pokynů; ostatní výchozí." if custom else
              "Tón, struktura a délka textu; zatím výchozí pokyny."),
             url="?tab=pokyny", button="Pokyny", optional=True),
        step(3, "Vzorové zprávy", bool(examples),
             (f"{len(examples)} vzorových zpráv." if examples else
              "U dobré vydané zprávy zvolte „Použít jako vzorovou“ – model dostane její styl."),
             url="?tab=pokyny", button="Vzorové zprávy", optional=True),
        step(4, "Hodnocení textů", stats.get("celkem", 0) > 0,
             (f"{stats.get('celkem', 0)} hodnocených zpráv." if stats.get("celkem") else
              "U textu od modelu označte, jak se povedl; podle toho se ladí pokyny."),
             url="?tab=kvalita", button="Kvalita textů"),
        step(5, "Zkušební sada", bool(test_set),
             (f"{len(test_set)} zpráv ve zkušební sadě." if test_set else
              "Vybrané vydané zprávy, na kterých se zkouší jiný model nebo nové pokyny."),
             url="?tab=sada", button="Zkušební sada", optional=True),
    ]
