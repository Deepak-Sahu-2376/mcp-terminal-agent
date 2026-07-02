import os
import asyncio
from langchain_core.messages import AIMessage
from huggingface_hub import InferenceClient

class SimpleHuggingFaceWrapper:
    """Wrapper to interact with Hugging Face models using chat_completion."""
    def __init__(self, model_name: str):
        self.client = InferenceClient(model=model_name, token=os.getenv("HUGGINGFACEHUB_API_TOKEN"))
    
    async def ainvoke(self, input_val) -> AIMessage:
        if isinstance(input_val, list):
            formatted_messages = []
            for msg in input_val:
                role = "user" if msg.type == "human" else "assistant"
                formatted_messages.append({"role": role, "content": msg.content})
        else:
            formatted_messages = [{"role": "user", "content": str(input_val)}]
            
        response = await asyncio.to_thread(self.client.chat_completion, formatted_messages)
        return AIMessage(content=response.choices[0].message.content)
