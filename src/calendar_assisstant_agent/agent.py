"""Tool-calling agent built with LangChain + Gemini."""
from langchain_classic.agents import AgentExecutor, create_tool_calling_agent
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage

from src.calendar_assisstant_agent.llm import get_llm
from src.calendar_assisstant_agent.prompt import build_prompt
from src.tools import ALL_TOOLS


def build_agent(verbose: bool = True) -> AgentExecutor:
    agent = create_tool_calling_agent(get_llm(), ALL_TOOLS, build_prompt())
    return AgentExecutor(
        agent=agent,
        tools=ALL_TOOLS,
        verbose=verbose,
        max_iterations=8,
        handle_parsing_errors=True,
    )


def _content_to_text(content) -> str:
    """Gradio/Gemini content can be a string or a list of parts."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(p.get("text", "") if isinstance(p, dict) else str(p) for p in content)
    if isinstance(content, dict):
        return content.get("text", "")
    return str(content or "")


def history_to_messages(history: list[dict]) -> list[BaseMessage]:
    """Convert Gradio 'messages' history into LangChain messages."""
    messages: list[BaseMessage] = []
    for msg in history or []:
        text = _content_to_text(msg.get("content"))
        if not text:
            continue
        cls = HumanMessage if msg.get("role") == "user" else AIMessage
        messages.append(cls(content=text))
    return messages


def run_agent(executor: AgentExecutor, user_input: str, history: list[dict] | None = None) -> str:
    result = executor.invoke({"input": user_input, "chat_history": history_to_messages(history)})
    return _content_to_text(result.get("output"))
