"""Connection settings shared by cloud APIs and private OpenAI-compatible servers."""

import os
import json
from pathlib import Path

from dotenv import load_dotenv


def model_connection(prefix: str) -> dict:
    load_dotenv(Path(__file__).resolve().parents[1] / ".env")
    names = {key: f"{prefix}_{key.upper()}" for key in ("base_url", "api_key", "model")}
    values = {key: os.environ.get(name, "").strip() for key, name in names.items()}
    missing = [names[key] for key, value in values.items() if not value]
    if missing:
        raise ValueError("Missing model configuration: " + ", ".join(missing))
    if prefix == "LLM" and os.environ.get("LLM_EXTRA_BODY"):
        extra_body = json.loads(os.environ["LLM_EXTRA_BODY"])
        if not isinstance(extra_body, dict):
            raise ValueError("LLM_EXTRA_BODY must be a JSON object")
        values["extra_body"] = extra_body
    if prefix == "EMBEDDING":
        for variable, parameter in (("EMBEDDING_DIMENSIONS", "dimensions"),
                                    ("EMBEDDING_BATCH_SIZE", "chunk_size")):
            if os.environ.get(variable):
                value = int(os.environ[variable])
                if value <= 0:
                    raise ValueError(f"{variable} must be positive")
                values[parameter] = value
    return values
