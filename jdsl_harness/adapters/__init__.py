"""Host + import adapters: translate host hooks and foreign logs into the one
canonical jdsl event schema."""

from jdsl_harness.adapters import claude_code, gemini_cli, generic_mcp, import_jsonl, opencode

__all__ = ["claude_code", "gemini_cli", "generic_mcp", "import_jsonl", "opencode"]
