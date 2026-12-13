"""A stand-in for the OpenRouter API, used by the end-to-end test and for local UI work.

Run: python -m tests.e2e.mock_openrouter --port 8799
Then start the sidecar with OPENROUTER_BASE_URL=http://127.0.0.1:8799/v1.

Behaviour:
- a prompt mentioning "files" triggers one filesystem.list_directory tool call;
- a prompt containing "save a note" triggers one filesystem.write_file call on approved.txt,
  answered with "Saved approved.txt." when it ran or "Okay, I left it alone." when it did not;
- an approval-reply classification request (system message carrying CLASSIFY_MARKER) answers
  always / allow / deny / other from the words in the reply;
- the launch greeting (system message carrying GREETING_MARKER) says hello by the profile name;
- "remember that X" calls memory__remember with X;
- "echo via mcp" / "shout via mcp" call the e2e MCP server's echo (read) / shout (change) tools;
- "use the tidy skill" loads the notes:tidy plugin skill;
- any other prompt is answered with a short markdown reply that quotes it.
"""

import argparse
import json

import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import StreamingResponse

from llm.approval_reply import CLASSIFY_MARKER
from llm.greeting import GREETING_MARKER

app = FastAPI()

MODELS = [
    {"id": "mock/fast", "name": "Mock Fast"},
    {"id": "anthropic/claude-3.5-sonnet", "name": "Claude 3.5 Sonnet"},
]


def _sse(chunks: list[dict]):
    for chunk in chunks:
        yield f"data: {json.dumps({'choices': [{'delta': chunk}]})}\n\n"
    yield "data: [DONE]\n\n"


def _words(text: str) -> list[dict]:
    return [{"content": part + " "} for part in text.split(" ")]


def _classify(reply: str) -> str:
    reply = reply.lower()
    if "don't ask" in reply or "always" in reply:
        return "always"
    if any(word in reply for word in ("yes", "go ahead", "sure")):
        return "allow"
    if any(word in reply for word in ("no", "nah", "wait")):
        return "deny"
    return "other"


def _call(name: str, arguments: dict) -> list[dict]:
    return [{"tool_calls": [{"index": 0, "id": "call_1", "type": "function",
                             "function": {"name": name, "arguments": json.dumps(arguments)}}]}]


TOOL_REPLIES = {
    "memory__remember": lambda data: "Got it, I'll remember that.",
    "mcp__e2e__echo": lambda data: f"The server said: {data.get('text')}",
    "mcp__e2e__shout": lambda data: f"Shouted: {data.get('text')}",
    "skills__load": lambda data: "Loaded the skill. " + (data.get("instructions") or "").splitlines()[-1],
}


def _reply(messages: list[dict]) -> list[dict]:
    last = messages[-1]
    if messages[0]["role"] == "system" and CLASSIFY_MARKER in messages[0]["content"]:
        return [{"content": _classify(str(last.get("content", "")))}]
    if messages[0]["role"] == "system" and GREETING_MARKER in messages[0]["content"]:
        context = json.loads(str(last["content"]).partition("\n")[2])
        name = context.get("profile", {}).get("name", "friend")
        return _words(f"Good {context['part_of_day']}, {name}! Nice to see you again.")
    if last["role"] == "tool" and last.get("name") in TOOL_REPLIES:
        result = json.loads(last["content"])
        if not result.get("success"):
            return _words(f"That didn't work: {result.get('error')}")
        return _words(TOOL_REPLIES[last["name"]](result.get("data") or {}))
    if last["role"] == "tool" and last.get("name") == "filesystem__write_file":
        ran = json.loads(last["content"]).get("success")
        return _words("Saved approved.txt." if ran else "Okay, I left it alone.")
    if last["role"] == "tool":
        listing = json.loads(last["content"]).get("data") or {}
        names = [entry.get("name", "?") for entry in listing.get("entries", [])][:8]
        text = "Your working folder contains:\n\n" + "\n".join(f"- `{name}`" for name in names)
        return [{"content": part + " "} for part in text.split(" ")]

    prompt = str(last.get("content", ""))
    lowered = prompt.lower()
    if lowered.startswith("tidy this note: "):  # what the notes plugin's /notes:go command expands to
        return [{"content": "Tidied: " + prompt[len("tidy this note: "):]}]
    if lowered.startswith("remember that "):
        return _call("memory__remember", {"text": prompt[len("remember that "):]})
    if "echo via mcp" in lowered:
        return _call("mcp__e2e__echo", {"text": "from e2e"})
    if "shout via mcp" in lowered:
        return _call("mcp__e2e__shout", {"text": "quiet please"})
    if "use the tidy skill" in lowered:
        return _call("skills__load", {"name": "notes:tidy"})
    if "save a note" in prompt.lower():
        arguments = {"path": "approved.txt", "content": "hello from the e2e test"}
        return [{"tool_calls": [{
            "index": 0, "id": "call_1", "type": "function",
            "function": {"name": "filesystem__write_file", "arguments": json.dumps(arguments)},
        }]}]
    if "files" in prompt.lower():
        return [{"tool_calls": [{
            "index": 0, "id": "call_1", "type": "function",
            "function": {"name": "filesystem__list_directory", "arguments": json.dumps({"path": "."})},
        }]}]
    text = f"**Mock reply.** You asked: {prompt}"
    return [{"content": part + " "} for part in text.split(" ")]


@app.get("/v1/models")
def models():
    return {"data": MODELS}


@app.post("/v1/chat/completions")
async def completions(request: Request):
    body = await request.json()
    chunks = _reply(body["messages"])
    if body.get("stream"):
        return StreamingResponse(_sse(chunks), media_type="text/event-stream")
    content = "".join(chunk.get("content", "") for chunk in chunks).strip()
    return {"choices": [{"message": {"role": "assistant", "content": content}}]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8799)
    uvicorn.run(app, host="127.0.0.1", port=parser.parse_args().port, log_level="warning")
