import os
from typing import Dict, Any
from langchain_openai import ChatOpenAI
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_ollama import ChatOllama
from chatbot.models.huggingface import SimpleHuggingFaceWrapper

def get_llm(model_config: Dict[str, Any]):
    """Returns the corresponding LLM instance based on model provider configuration."""
    provider = model_config["provider"]
    name = model_config["model_name"]
    
    if provider == "openai":
        return ChatOpenAI(model=name, api_key=os.getenv("OPENAI_API_KEY"))
    elif provider == "google":
        return ChatGoogleGenerativeAI(model=name, google_api_key=os.getenv("GOOGLE_API_KEY"))
    elif provider == "huggingface":
        return SimpleHuggingFaceWrapper(name)
    elif provider == "ollama":
        base_url = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
        return ChatOllama(model=name, base_url=base_url, num_ctx=16384)

    raise ValueError(f"Unknown provider: {provider}")
