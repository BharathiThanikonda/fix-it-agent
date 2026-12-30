"""All the Gemini code lives here.

To switch to another model company, write a new file with the same Chat class
(ask, send_tool_results, send_last_results, tokens, waited), embed_guides and
embed_question, and change the imports in agent.py and repair_guides.py.
"""

import os
import time
from dataclasses import dataclass, field

import httpx2
from dotenv import load_dotenv
from google import genai
from google.genai import errors, types

import settings


# Problems that often go away if we wait
TEMPORARY_ERRORS = {
    429: "Rate limit reached",
    503: "Gemini is overloaded",
    504: "Gemini took too long",
}


class ModelError(Exception):
    """The model could not answer."""


@dataclass
class ToolCall:
    id: str | None
    name: str
    args: dict


@dataclass
class Reply:
    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)


def make_client(timeout_seconds):
    load_dotenv()
    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        raise ModelError("GEMINI_API_KEY is missing. Add it to the .env file.")
    return genai.Client(
        api_key=key,
        http_options=types.HttpOptions(
            timeout=timeout_seconds * 1000,  # milliseconds
            retry_options=types.HttpRetryOptions(attempts=1),  # we retry ourselves
        ),
    )


def embed(texts):
    """Turn each text into a vector: a list of numbers that stands for its meaning."""
    client = make_client(timeout_seconds=20)
    try:
        response = client.models.embed_content(
            model=settings.SEARCH_MODEL,
            # Each text in its own Content, or Gemini mixes them all into one vector
            contents=[types.Content(parts=[types.Part.from_text(text=text)]) for text in texts],
            config=types.EmbedContentConfig(output_dimensionality=settings.VECTOR_SIZE),
        )
    except (errors.APIError, httpx2.HTTPError) as error:
        raise ModelError(f"Gemini search error: {str(error)[:200]}") from error
    vectors = [item.values or [] for item in response.embeddings or []]
    if len(vectors) != len(texts) or not all(vectors):
        raise ModelError("Gemini did not send one vector per text.")
    return vectors


def embed_guides(guides):
    """Vectors for a list of (title, text). This model wants this exact layout."""
    return embed([f"title: {title} | text: {text}" for title, text in guides])


def embed_question(question):
    return embed([f"task: search result | query: {question}"])[0]


class Chat:
    """One conversation with Gemini. It remembers every message so far."""

    def __init__(self, instructions, tools):
        self.client = make_client(timeout_seconds=60)
        self.config = types.GenerateContentConfig(
            system_instruction=instructions,
            tools=[types.Tool(function_declarations=[
                types.FunctionDeclaration(
                    name=tool["name"],
                    description=tool["description"],
                    parameters_json_schema=tool["parameters"],
                )
                for tool in tools
            ])],
            # Our own loop runs the tools, not the Gemini library
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
        )
        self.messages = []
        self.tokens = {"input": 0, "output": 0, "thinking": 0, "total": 0}
        self.waited = 0  # seconds spent waiting because of rate limits or overload

    def ask(self, text):
        """Send a normal message."""
        return self._send([types.Part.from_text(text=text)])

    def send_tool_results(self, results):
        """Send back a list of (tool_call, result) pairs."""
        return self._send(self._result_parts(results))

    def send_last_results(self, results):
        """Like send_tool_results, but the model must answer now, without more tools."""
        self.config.tool_config = types.ToolConfig(
            function_calling_config=types.FunctionCallingConfig(
                mode=types.FunctionCallingConfigMode.NONE
            )
        )
        note = types.Part.from_text(
            text="You have no steps left. Write your final answer now from the evidence you have."
        )
        return self._send([*self._result_parts(results), note])

    @staticmethod
    def _result_parts(results):
        return [
            types.Part(function_response=types.FunctionResponse(
                id=call.id, name=call.name, response=result
            ))
            for call, result in results
        ]

    def _send(self, parts):
        self.messages.append(types.Content(role="user", parts=parts))
        response = self._request_with_retry()
        self._count_tokens(response.usage_metadata)

        content = response.candidates[0].content if response.candidates else None
        if not content or not content.parts:
            raise ModelError("Gemini sent back an empty answer.")

        # Keep the answer exactly as it came: Gemini needs its hidden notes back
        self.messages.append(content)

        reply = Reply()
        for part in content.parts:
            if part.function_call:
                call = part.function_call
                reply.tool_calls.append(ToolCall(call.id, call.name or "", dict(call.args or {})))
            elif part.text and not part.thought:
                reply.text += part.text
        return reply

    def _request_with_retry(self):
        for attempt in range(1, settings.MAX_TRIES + 1):
            try:
                return self.client.models.generate_content(
                    model=settings.MODEL, contents=self.messages, config=self.config
                )
            except errors.APIError as error:
                problem = TEMPORARY_ERRORS.get(error.code)
                if not problem:
                    raise ModelError(f"Gemini error {error.code}: {error.message}") from error

                # Use the wait Gemini suggests, or 5, 10, 20, 40 seconds
                wait = suggested_wait(error) or 5 * 2 ** (attempt - 1)
                if attempt == settings.MAX_TRIES or wait > settings.MAX_WAIT_SECONDS:
                    raise ModelError(
                        f"{problem}, and waiting did not help. If the daily limit "
                        f"is used up, try again tomorrow. Details: {error.message}"
                    ) from error
                print(f"{problem}. Waiting {wait:.0f} seconds...")
                time.sleep(wait)
                self.waited += wait

        raise ModelError("MAX_TRIES in settings.py must be at least 1.")

    def _count_tokens(self, usage):
        if not usage:
            return
        self.tokens["input"] += usage.prompt_token_count or 0
        self.tokens["output"] += usage.candidates_token_count or 0
        self.tokens["thinking"] += usage.thoughts_token_count or 0
        self.tokens["total"] += usage.total_token_count or 0


def suggested_wait(error):
    """Find the wait time in Gemini's error message, if it sent one."""
    body = error.details if isinstance(error.details, dict) else {}
    for detail in body.get("error", {}).get("details", []):
        delay = str(detail.get("retryDelay", ""))  # looks like "34s"
        if delay.endswith("s"):
            try:
                return float(delay[:-1]) + 1
            except ValueError:
                pass
    return None
