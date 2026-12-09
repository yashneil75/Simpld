"""The tools one chat turn can use: Simpld's built-in tools plus pluggable providers.

A provider (skills, MCP servers, memory) is a per-turn snapshot with tools(), instructions(),
prepare(), auto(), execute() and display(), and optionally invoked(), remember() and
preamble() (text for the very start of the system message).
The tool list is fixed when the Toolbox is built, so it stays the same for the whole
turn and the model's prompt prefix (and its KV cache) does not shift under it.
"""
import inspect
import json
import logging
import re

from backend import local_tools

log = logging.getLogger("simpld.toolbox")

NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
# Text that a chat template reads as structure, not words: turn boundaries such as
# <|im_end|>, and the tags around reasoning and tool calls. The model servers read
# these out of plain prompt text, so a skill or connector could use them to fake a
# turn from the person or from Simpld.
_CONTROL = re.compile(r"<(?=\|[^<>|\s]{1,40}\|>|/?(?:tool_call|tool_response|think|s|eos|bos|start_of_turn|end_of_turn)>)")
MAX_INVOCATIONS = 2       # explicit /tool invocations run per message
RESULT_CHARS = 60000      # most characters of a provider result sent to the model


def defuse(value):
    """`value` with chat-template control text made inert, through lists and dicts.

    A zero-width space after the opening "<" keeps the text readable but stops it
    from matching a special token.
    """
    if isinstance(value, str):
        return _CONTROL.sub("<\u200b", value)
    if isinstance(value, list):
        return [defuse(item) for item in value]
    if isinstance(value, dict):
        return {key: defuse(item) for key, item in value.items()}
    return value


def _defuse_schema(value):
    """A tool schema with its free text (descriptions, titles) defused.

    Names, enum values and the like are left alone: the model has to write those
    back exactly.
    """
    if isinstance(value, list):
        return [_defuse_schema(item) for item in value]
    if isinstance(value, dict):
        return {key: defuse(item) if key in ("description", "title") and isinstance(item, str) else _defuse_schema(item)
                for key, item in value.items()}
    return value


class Toolbox:
    def __init__(self, providers=()):
        self.tools = list(local_tools.TOOLS)
        self._owners = {}
        self._providers = []
        names = set(local_tools.NAMES)
        notes = []
        starts = []
        for provider in providers:
            try:
                listed = list(provider.tools() or [])
                text = provider.instructions() or ""
            except Exception:
                log.exception("A tool provider could not list its tools; leaving it out of this turn.")
                continue
            self._providers.append(provider)
            for tool in listed:
                try:
                    name = tool["function"]["name"]
                except (KeyError, TypeError):
                    log.warning("Skipping a tool without a function name: %r", tool)
                    continue
                if not isinstance(name, str) or not NAME.fullmatch(name):
                    log.warning("Skipping a tool with an unusable name: %r", name)
                    continue
                if name in names:
                    # Built-in tools win, then whichever provider listed the name first.
                    log.warning("Skipping tool %s: another tool already has that name.", name)
                    continue
                names.add(name)
                self._owners[name] = provider
                self.tools.append(_defuse_schema(tool))
            if isinstance(text, str) and text.strip():
                notes.append(defuse(text.strip()))
            # Text a provider wants at the very start of the system message (memory):
            # what changes least goes first, so the prompt's cached prefix lasts.
            start = getattr(provider, "preamble", None)
            if callable(start):
                try:
                    start = start()
                except Exception:
                    log.exception("A tool provider could not give its preamble; leaving it out of this turn.")
                    start = ""
                if isinstance(start, str) and start.strip():
                    starts.append(defuse(start.strip()))
        self.instructions = "\n\n".join(notes)
        self.preamble = "\n\n".join(starts)

    def _owner(self, name):
        provider = self._owners.get(name)
        if provider is None and name not in local_tools.NAMES:
            raise ValueError(f"Unknown tool: {name}")
        return provider

    def prepare(self, name, arguments):
        """The arguments to execute with. Raises ValueError the model can act on."""
        provider = self._owner(name)
        if provider is None:
            local_tools.validate(name, arguments)
            return arguments
        return provider.prepare(name, dict(arguments))

    def auto(self, name, permission_mode, arguments=None):
        """True if this call may run without asking the person.

        A provider whose auto() takes a third parameter also sees the call's
        prepared arguments (a screenshot that saves a file asks first).
        """
        provider = self._owners.get(name)
        if provider is None:
            return name in local_tools.AUTO.get(permission_mode, set())
        try:
            if arguments is not None and len(inspect.signature(provider.auto).parameters) > 2:
                return bool(provider.auto(name, permission_mode, arguments))
            return bool(provider.auto(name, permission_mode))
        except Exception:
            log.exception("Could not check whether %s may run without asking.", name)
            return False

    async def execute(self, name, arguments, project):
        provider = self._owner(name)
        if provider is None:
            return await local_tools.execute(name, arguments, project)
        result = await provider.execute(name, arguments, project)
        if not isinstance(result, dict):
            result = {"result": result}
        # Images are checked and sized by tool_chat, not counted as text here.
        pictures = result.get("images") if getattr(provider, "sends_images", False) else None
        result = {key: value for key, value in result.items() if key != "images"}
        text = json.dumps(defuse(result), default=str)
        if len(text) > RESULT_CHARS:
            # Keep an oversized result from filling the model's context.
            result = {"result": text[:RESULT_CHARS], "truncated": True,
                      "note": f"The result was longer than {RESULT_CHARS} characters, so only its start is shown."}
        else:
            result = json.loads(text)  # plain JSON, safe to store and send back
        if pictures:
            result["images"] = pictures
        return result

    def display(self, name, arguments=None):
        """UI metadata for a provider tool, or None.

        A provider whose display() takes the call's arguments gets them, so one
        tool can describe itself per call (the skill tool names the skill it loads).
        """
        provider = self._owners.get(name)
        if provider is None:
            return None
        try:
            if arguments is not None and len(inspect.signature(provider.display).parameters) > 1:
                display = provider.display(name, arguments)
            else:
                display = provider.display(name)
        except Exception:
            log.exception("Could not get display details for %s.", name)
            return None
        return display if isinstance(display, dict) else None

    def invocations(self, text):
        """Tool calls the person's message asks for explicitly (e.g. /skill-name)."""
        calls = []
        for provider in self._providers:
            invoked = getattr(provider, "invoked", None)
            if not callable(invoked):
                continue
            try:
                call = invoked(text)
            except Exception:
                log.exception("A tool provider failed to read the message for invocations.")
                continue
            if (isinstance(call, dict) and self._owners.get(call.get("name")) is provider
                    and isinstance(call.get("arguments", {}), dict)):
                calls.append({"name": call["name"], "arguments": dict(call.get("arguments") or {})})
        return calls[:MAX_INVOCATIONS]

    def can_remember(self, name):
        provider = self._owners.get(name)
        return provider is not None and callable(getattr(provider, "remember", None))

    def remember(self, name):
        """Store "always allow" for a tool. Returns True if stored; never raises."""
        if not self.can_remember(name):
            return False
        try:
            return bool(self._owners[name].remember(name))
        except Exception:
            log.exception("Could not remember the choice to always allow %s.", name)
            return False
