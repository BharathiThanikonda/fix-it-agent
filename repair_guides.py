"""Finds the repair guides that fit a problem, by meaning and not by exact words.

Every guide is turned into a list of numbers (a "vector"). Texts that mean similar things
get similar numbers, so we compare the question's numbers with those of every guide.

Try it:  .venv/bin/python repair_guides.py "the pod runs but never answers"
"""

import hashlib
import json
import sys
from pathlib import Path

import settings
from llm_gemini import ModelError, embed_guides, embed_question
from tools import ToolError

FOLDER = Path(__file__).parent / "repair_guides"
SAVED_VECTORS = Path(__file__).parent / "guide_vectors.json"
MAX_QUESTION_CHARS = 500


def read_guides():
    """Every guide as (title, text)."""
    guides = []
    for file in sorted(FOLDER.glob("*.md")):
        title, text = file.read_text().split("\n", 1)
        guides.append((title.lstrip("# ").strip(), text.strip()))
    return guides


def get_vectors(guides):
    """The guides' vectors. Saved in a file, and only made again if something changed."""
    recipe = json.dumps([settings.SEARCH_MODEL, settings.VECTOR_SIZE, guides])
    version = hashlib.sha256(recipe.encode()).hexdigest()
    try:
        saved = json.loads(SAVED_VECTORS.read_text())
        if saved["version"] == version:
            return saved["vectors"]
    except (OSError, ValueError, KeyError):
        pass  # no saved file yet, or a broken one: make a new one
    vectors = embed_guides(guides)
    # Write a second file and swap it in, so nobody can read a half-written one
    new = SAVED_VECTORS.with_suffix(f".{version[:8]}.tmp")
    new.write_text(json.dumps({"version": version, "vectors": vectors}))
    new.replace(SAVED_VECTORS)
    return vectors


def similarity(a, b):
    """1 means the same meaning, 0 means nothing in common. The vectors have length 1."""
    return sum(x * y for x, y in zip(a, b))


def search(question):
    """All guides with their score, best first."""
    guides = read_guides()
    question_vector = embed_question(question[:MAX_QUESTION_CHARS])
    scores = [similarity(question_vector, vector) for vector in get_vectors(guides)]
    return sorted(zip(scores, guides), reverse=True)


def search_repair_guides(symptoms):
    """The guides that fit the symptoms best."""
    if not isinstance(symptoms, str) or not symptoms.strip():
        raise ToolError("describe the symptoms in a few words")
    try:
        best = search(symptoms)[:settings.GUIDES_TO_SHOW]
    except ModelError as error:
        raise ToolError(f"could not search the guides, go on without them: {error}")
    return {
        "note": "General advice, not evidence. Use a guide only if its symptoms match what "
        "you saw in this app.",
        "guides": [
            {"title": title, "match": round(score, 2), "text": text}
            for score, (title, text) in best
        ],
    }


GUIDES_TOOL = {
    "name": "search_repair_guides",
    "description": "Search our repair guides for a problem like this one. They say how to tell "
    "similar problems apart and which fix works. Use it after you have looked at the app, and "
    "before you decide on the cause and the fix.",
    "parameters": {
        "type": "object",
        "properties": {"symptoms": {
            "type": "string",
            "description": "What you saw, in one or two sentences: pod status, errors, what did "
            "or did not change",
        }},
        "required": ["symptoms"],
    },
    "function": search_repair_guides,
}


if __name__ == "__main__":
    for score, (title, _) in search(" ".join(sys.argv[1:]) or "the pod runs but never answers"):
        print(f"{score:.2f}  {title}")
