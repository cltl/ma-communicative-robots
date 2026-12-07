"""An LLM agent served by llama.cpp's llama-server through its
OpenAI-compatible API.
"""
import logging
from typing import List, Optional, Tuple

from openai import OpenAI

from cltl.llm.api import LLM

logger = logging.getLogger(__name__)

_DEFAULT_HOST = "http://localhost:9009"
_DEFAULT_MODEL = "Qwen/Qwen2.5-7B-Instruct-GGUF:Q4_K_M"
_DEFAULT_TEMPERATURE = 0.3
_DEFAULT_MAX_TOKENS = 50

_BASE_INSTRUCTION = ("You are a conversational agent talking with a human user. "
                     "Keep your answers short and conversational.")

_LOOK_INSTRUCTION = (
    "You classify utterances that a user says to a robot with a camera. "
    "Answer YES if the user asks the robot to look, or to tell what it sees or saw, "
    "e.g. 'What do you see?', 'Look at this', 'What is in front of you?', "
    "'Can you describe the room?', 'Wat zie je?'. "
    "Answer NO for anything else, e.g. 'I look forward to it', 'Look it up for me', "
    "'What is a window?', 'Do you like paintings?'. "
    "Answer with YES or NO only.")


class LLMImpl(LLM):
    @classmethod
    def from_config(cls, config_manager):
        config = config_manager.get_config("cltl.llm")

        return cls(model=config.get("model") if "model" in config else _DEFAULT_MODEL,
                   host=config.get("host") if "host" in config else _DEFAULT_HOST,
                   temperature=config.get_float("temperature") if "temperature" in config else _DEFAULT_TEMPERATURE,
                   max_tokens=config.get_int("max_tokens") if "max_tokens" in config else _DEFAULT_MAX_TOKENS,
                   api_key=config.get("api_key") if "api_key" in config else None,
                   instruction=config.get("instruction") if "instruction" in config else None)

    def __init__(self, model: str = _DEFAULT_MODEL,
                 host: str = _DEFAULT_HOST,
                 temperature: float = _DEFAULT_TEMPERATURE,
                 max_tokens: int = _DEFAULT_MAX_TOKENS,
                 api_key: str = None,
                 instruction: str = None):
        """
        Parameters
        ----------
        model : str
            Name of the model. llama-server serves a single model and ignores this.
        host : str
            Address of the llama-server, e.g. "http://localhost:9009".
        temperature : float
            Sampling temperature.
        max_tokens : int
            Maximum length of a reply in tokens.
        api_key : str
            API key, only needed if llama-server was started with --api-key.
        instruction : str
            Additional system instruction, e.g. the role the agent plays.
        """
        self._client = OpenAI(base_url=f"{host.rstrip('/')}/v1", api_key=api_key or "no-key")
        self._model = model
        self._temperature = temperature
        self._max_tokens = max_tokens
        self._instruction = instruction

    def respond(self, statement: str, history: List[Tuple[str, str]] = None,
                observations: List[str] = None) -> Optional[str]:
        instructions = [_BASE_INSTRUCTION]
        if self._instruction:
            instructions.append(self._instruction)
        if observations:
            instructions.append("You currently see: " + ", ".join(observations) + ".")

        messages = ([{"role": "system", "content": "\n".join(instructions)}]
                    + [{"role": role, "content": text} for role, text in (history or [])]
                    + [{"role": "user", "content": statement}])

        response = self._client.chat.completions.create(model=self._model, messages=messages,
                                                        temperature=self._temperature,
                                                        max_tokens=self._max_tokens)
        answer = response.choices[0].message.content

        return answer.strip() if answer else None

    def is_look_request(self, statement: str) -> bool:
        messages = [{"role": "system", "content": _LOOK_INSTRUCTION},
                    {"role": "user", "content": statement}]
        try:
            response = self._client.chat.completions.create(model=self._model, messages=messages,
                                                            temperature=0, max_tokens=3)
        except Exception:
            logger.exception("Could not classify %r as a look request", statement)
            return False

        answer = (response.choices[0].message.content or "").strip().upper()
        logger.debug("Look request %r: %s", statement, answer)

        return answer.startswith("YES")
