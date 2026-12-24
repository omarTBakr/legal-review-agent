"""A conversation with tools, in words no provider owns. Each client translates."""

from dataclasses import dataclass, field


@dataclass(frozen=True)
class ToolSpec:
    """One tool as the model is told about it. `parameters` is a JSON schema."""

    name: str
    description: str
    parameters: dict

    def to_dict(self) -> dict:
        return {
            "type": "function",
            "function": {"name": self.name, "description": self.description, "parameters": self.parameters},
        }


@dataclass(frozen=True)
class ToolCall:
    """The model asking for a tool. `arguments` is None when what it wrote was not an object."""

    id: str
    name: str
    arguments: dict | None


@dataclass(frozen=True)
class ChatMessage:
    """One message. `tool_call_id` ties a tool's answer to the call that asked for it."""

    role: str
    content: str = ""
    tool_calls: tuple[ToolCall, ...] = field(default=())
    tool_call_id: str = ""
    tool_name: str = ""
