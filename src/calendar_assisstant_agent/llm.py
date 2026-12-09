"""LLM factory: Google Gemini (free tier) through LangChain."""
from langchain_google_genai import ChatGoogleGenerativeAI

from src.calendar_assisstant_agent import config


def get_llm() -> ChatGoogleGenerativeAI:
    if not config.GOOGLE_API_KEY:
        raise RuntimeError("GOOGLE_API_KEY is missing. Add it to your .env file.")
    return ChatGoogleGenerativeAI(
        model=config.GEMINI_MODEL,
        temperature=config.TEMPERATURE,
        max_retries=2,
    )
