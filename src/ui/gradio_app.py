"""Gradio chat interface for the calendar assistant agent."""
import gradio as gr

from src.calendar_assisstant_agent import config
from src.calendar_assisstant_agent.agent import build_agent, run_agent

_executor = None


def _get_executor():
    global _executor
    if _executor is None:
        _executor = build_agent()
    return _executor


def respond(message: str, history: list[dict]) -> str:
    try:
        return run_agent(_get_executor(), message, history)
    except Exception as exc:
        msg = str(exc)
        if "429" in msg or "RESOURCE_EXHAUSTED" in msg:
            return ("⚠️ The free Gemini quota was hit. Wait a minute and retry, or set "
                    "GEMINI_MODEL=gemini-3.5-flash-lite in your .env.")
        return f"⚠️ Something went wrong: {msg}"


def create_app() -> gr.Blocks:
    with gr.Blocks(title="AI Calendar Assistant") as demo:
        gr.Markdown(
            f"# 📅 AI Calendar Assistant\n"
            f"Manage your calendar, create events, and generate reports. "
            f"<small>Model: `{config.GEMINI_MODEL}`</small>"
        )
        gr.ChatInterface(
            fn=respond,
            chatbot=gr.Chatbot(height=520),
            examples=[
                "Find me events from 9 AM to 11 AM today",
                "Create a meeting with John Doe at 2 PM tomorrow",
                "Update the location of my meeting with Jane Smith",
                "Delete my appointment with Bob Johnson",
            ],
        )
    return demo
