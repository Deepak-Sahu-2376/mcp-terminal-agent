import json
from typing import List, Dict, Any
from chatbot.config import MODELS_JSON_PATH

def get_model_registry() -> List[Dict[str, Any]]:
    """Loads and returns the model configuration registry."""
    with open(MODELS_JSON_PATH, "r") as f:
        return json.load(f)["models"]

def save_model_registry(models: List[Dict[str, Any]]):
    """Saves the model configuration registry."""
    with open(MODELS_JSON_PATH, "w") as f:
        json.dump({"models": models}, f, indent=2)
