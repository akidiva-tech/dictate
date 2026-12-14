"""Core: state machine, orchestrator, interfaces, errors, config models.

WHY no re-exports here: importing ``dictate.core`` must stay cheap and free of cycles.
Import from the specific module (for example ``dictate.core.config``).
"""
