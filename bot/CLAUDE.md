# bot/CLAUDE.md

Guidance for the Discord bot (`bot/`). Loaded when working under this directory.

---

## Cog System

Cogs live in `bot/cogs/{fun,gamification,moderation,system,utilities}/`. Auto-discovered by `bot/utils/constants.py::cogs_names()` — every `.py` file in those directories is loaded. No manual registration needed.

### Adding a command

1. Create `bot/cogs/<category>/my_command.py`
2. Implement `async def setup(bot): await bot.add_cog(MyCog(bot))`
3. Use `@command_enabled()` from `bot/utils/command_manager.py` to gate execution
4. Use `@administration_only()` from `bot/utils/decorators.py` for privileged commands
5. Restart the bot — cog loads and slash commands sync automatically

### Mandatory command pattern

```python
from utils.command_manager import command_enabled
from utils.decorators import administration_only

class MyCog(commands.Cog):
    @app_commands.command()
    @command_enabled()          # checks DB; responds ephemerally if disabled
    @administration_only()      # checks for ADMIN_ROLE_NAME role
    async def my_cmd(self, interaction: discord.Interaction):
        ...
```

`@command_enabled()` always queries the DB (cache bypassed) and sends an ephemeral error if the command is disabled. The key in `command_status` is the full name (`qualified_name`, e.g. `tombola creer`), read per guild; only decorated commands can be disabled. **Never skip this decorator.**

---

## Database Layer (`bot/utils/database.py`)

Global `asyncpg` pool shared across the process; manager singletons are initialized at import time.

**Rules:**
- Always `await` queries; never block the event loop
- Use the pool via `get_connection()` context manager — never open a new connection
- All DB-related code must run **after** `await init_database()` completes in `on_ready`

---

## Startup Order (critical)

`on_ready` must execute in this order:
1. `validate_config()`
2. `set_bot_instance(bot)` — wires bot into internal API
3. `await init_database()` + `await init_command_status_table()`
4. Member sync (`guild.chunk` → `voice_manager.sync_member`)
5. `await load_cogs()`
6. `bot.tree.sync()` — guild-scoped slash command sync

Anything that touches the DB or bot state must come after step 3.

---

## Logging (`bot/utils/logging.py`)

Structured logging via Discord embeds. Channel resolution priority:
- Specialized env var (e.g. `VOICE_LOG_CHANNEL_ID`) → falls back to `LOG_CHANNEL_ID`

Use the `@log_command()` decorator to log after successful execution. Don't call logging functions manually unless the decorator doesn't fit.

---

## Achievement Roles

When an achievement is unlocked (`AchievementsNotifier.notify`):
1. Role name = `{icon} {achievement_name}`
2. Role color = tier (Légendaire=gold, Épique=blue, Rare=orange, Commun=grey)
3. Role is created if it doesn't exist (requires bot **Gérer les rôles** permission, bot role above achievement roles)
4. Role is assigned to the member
5. DM sent with embed mentioning the role obtained

A one-shot `@tasks.loop(count=1)` task `backfill_roles` runs after `wait_until_ready()` to retroactively assign roles to all existing achievement holders in the DB.
