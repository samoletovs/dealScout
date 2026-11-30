"""dealScout household bot — a private Telegram co-pilot for the owner's household.

The public engine (``dealscout/``) finds deals; this bot is where the household talks to it.
It keeps each member's favourite and avoided brands, sizes, needs and watched pages, posts deal
cards with 👍 / 👎 / ✅ Bought buttons, and keeps a private feedback and purchase ledger.

Household data lives only in the bot's own storage (Azure Table Storage in the cloud, SQLite on
a laptop). See ``docs/bot.md`` for setup, usage, the engine API and the privacy rules.
"""
