"""Every sentence exists in all three languages, and the categories match the engine's config."""

from __future__ import annotations

import string
from pathlib import Path

import yaml
from dealbot import categories
from dealbot.i18n import MESSAGES, commands, pick_language, t

CONFIG = Path(__file__).resolve().parents[2] / "config.example.yaml"


def _placeholders(template: str) -> set[str]:
    return {field for _, field, _, _ in string.Formatter().parse(template) if field}


def test_all_languages_have_the_same_keys_and_placeholders():
    english = MESSAGES["en"]
    for language in ("lv", "ru"):
        assert set(MESSAGES[language]) == set(english), language
        for key, template in english.items():
            assert _placeholders(MESSAGES[language][key]) == _placeholders(template), (language, key)


def test_telegram_language_codes_map_to_a_spoken_language():
    assert (pick_language("lv"), pick_language("ru-RU"), pick_language("uk"), pick_language("de")) == (
        "lv", "ru", "ru", "en",
    )
    assert pick_language("de", default="lv") == "lv"


def test_command_menus_fit_telegram_limits():
    for language in ("en", "lv", "ru"):
        menu = commands(language)
        assert menu and all(1 <= len(description) <= 256 for _, description in menu)


def test_a_placeholder_named_language_does_not_clash():
    assert t("en", "profile_language", language="English") == "🌐 Language: English"


def _config_categories() -> set[str]:
    config = yaml.safe_load(CONFIG.read_text(encoding="utf-8"))
    found = set(config.get("sizes") or {})
    for band in ("must_buy", "good_offer", "never_above"):
        found |= set((config.get("deal") or {}).get(band) or {})
    return found


def test_every_engine_category_in_the_config_can_be_named_in_chat():
    """Fails when the config gains a category the bot cannot name. Bot-only ones are allowed."""
    assert categories.engine_keys() == _config_categories()


def test_the_bot_only_categories_are_womens_sizes_without_engine_bands():
    bot_only = set(categories.keys()) - categories.engine_keys()

    assert bot_only == {"dress", "skirt", "top"}
    assert not bot_only & _config_categories()


def test_every_category_has_a_name_in_every_language():
    for key in categories.keys():
        for language in ("en", "lv", "ru"):
            assert categories.label(key, language) != key


def test_the_longest_alias_wins():
    assert categories.find("dress shirt size 41")[0] == "shirt_formal"
    assert categories.find("winter jacket size 52")[0] == "outerwear"
    assert categories.resolve("Apavi") == "shoes" and categories.resolve("ЮБКА") == "skirt"
