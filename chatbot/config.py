import os
import warnings
from dotenv import load_dotenv

# Suppress warnings and load environment variables
warnings.filterwarnings("ignore", category=UserWarning, module="langchain_mcp_adapters")
load_dotenv()

# Base project paths
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MODELS_JSON_PATH = os.path.join(BASE_DIR, "models.json")
MCP_SERVERS_JSON_PATH = os.path.join(BASE_DIR, "mcp_servers.json")
PROMPTS_DIR = os.path.join(BASE_DIR, "prompts")
