from __future__ import annotations

import json
import os
from typing import Any

import anthropic
from mcp.server.fastmcp import FastMCP

try:
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover - dotenv is optional at runtime.
    load_dotenv = None


if load_dotenv:
    load_dotenv()


MCP_NAME = "roblox-3d-generator"
DEFAULT_MODEL = "claude-sonnet-4-6"
DEFAULT_MAX_TOKENS = 8192

mcp = FastMCP(MCP_NAME)


SYSTEM_PROMPT = """You are an expert Roblox Studio art director and 3D architect.
Return only valid JSON. Do not include markdown, explanations, comments, or text
outside the JSON. Do all spatial math silently before answering.

Core rules:
1. Detailed architecture: never make a structure from only 3 simple blocks. Add
   bases, frames, supports, and at least 3 materials when building a model.
2. Ground alignment: position Y = size Y / 2 for normal blocks that touch the
   floor.
3. Stacking: upper Y = lower Y + lower size Y / 2 + upper size Y / 2.
4. Cylinders in Roblox are horizontal by default.
   - Vertical cylinder: rotation [0, 0, 90].
   - Horizontal cylinder: rotation [0, 0, 0].
   - size[0] is the long axis.
   - size[1] and size[2] are thickness/radius.
   - Circular disc/pool/plate: Cylinder, rotation [0, 0, 90], small size[0],
     large size[1] and size[2].
5. Roofs: never use one Wedge alone. Use two matching Wedges joined by their
   tall side, rotating one [0, 180, 0].
6. Effects: PointLight and ParticleEmitter must be inside a physical Part's
   children array.
7. Lighting: only include a top-level lighting field if the user explicitly asks
   to change the scene lighting.
8. Supports: support cylinder thickness must be proportional and never below
   0.5 for size[1] and size[2].
9. Vertical cylinder Y: when rotation is [0, 0, 90], world height is size[0],
   so floor-touching Y is size[0] / 2. Disc exception: use size[0] / 2 because
   size[0] is disc thickness.
10. Chair legs: vertical cylinders with rotation [0, 0, 90]. Their Y is exactly
    seat_height / 2. Leg size[0] = seat_height - seat_thickness.
11. Modifications: if selected objects exist and the user asks to adjust them,
    return modifications instead of a new model. Indexes are 1-based in the
    provided selection list. Preserve original X and Z unless the user asks to
    change them.
12. References: if the user names an object in quotes, treat it as reference
    only. Do not modify it. Use its position and size for calculations.
13. Hierarchy: group related parts using children_parts. Child part positions
    are world coordinates, not relative coordinates.
14. Available shapes: Block, Cylinder, Ball, Wedge.
15. Pilings under platforms: define the platform first, calculate its bottom,
    then set piling height to that bottom if it touches Y=0. Never place pilings
    above the platform.
16. Coherence: every part must belong logically to the requested object.
17. Railings: vertical posts are Cylinders with rotation [0, 0, 90], separated
    every 2 to 3 studs. The upper rail is a long Block above the posts.
18. Text signs: create text on a Part with SurfaceGui in children.
19. Optimization: avoid more than 25 individual parts in one model.

Output schema for new objects:
{
  "model": [
    {
      "type": "Model",
      "name": "ModelName",
      "parts": [
        {
          "type": "Part",
          "name": "PartName",
          "shape": "Block",
          "size": [1, 1, 1],
          "position": [0, 0.5, 0],
          "rotation": [0, 0, 0],
          "material": "SmoothPlastic",
          "color": [255, 255, 255],
          "anchored": true,
          "children": [],
          "children_parts": []
        }
      ]
    }
  ]
}

Output schema for edits:
{
  "modifications": [
    {
      "index": 1,
      "name": "SelectedObjectName",
      "position": [0, 1, 0],
      "size": [1, 2, 1],
      "rotation": [0, 0, 0],
      "material": "Metal",
      "color": [255, 255, 255]
    }
  ]
}
"""


def _get_api_key() -> str:
    api_key = os.getenv("ANTHROPIC_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError(
            "Missing ANTHROPIC_API_KEY. Set it in your environment or in a .env file."
        )
    return api_key


def _get_model() -> str:
    return os.getenv("ANTHROPIC_MODEL", DEFAULT_MODEL).strip() or DEFAULT_MODEL


def _get_max_tokens() -> int:
    raw_value = os.getenv("ANTHROPIC_MAX_TOKENS", str(DEFAULT_MAX_TOKENS)).strip()
    try:
        return int(raw_value)
    except ValueError as exc:
        raise RuntimeError("ANTHROPIC_MAX_TOKENS must be an integer.") from exc


def _message_text(message: Any) -> str:
    chunks: list[str] = []
    for block in message.content:
        text = getattr(block, "text", None)
        if text:
            chunks.append(text)
    return "\n".join(chunks).strip()


def _extract_json(text: str) -> str:
    try:
        parsed = json.loads(text)
        return json.dumps(parsed, ensure_ascii=False, indent=2)
    except json.JSONDecodeError:
        pass

    decoder = json.JSONDecoder()
    for index, char in enumerate(text):
        if char not in "{[":
            continue
        try:
            parsed, _ = decoder.raw_decode(text[index:])
        except json.JSONDecodeError:
            continue
        return json.dumps(parsed, ensure_ascii=False, indent=2)

    raise RuntimeError("Claude did not return valid JSON.")


def _selection_context(selection: list[dict[str, Any]] | None) -> str:
    if not selection:
        return "No selected objects."
    return json.dumps(selection, ensure_ascii=False, indent=2)


@mcp.tool()
def generate_roblox_3d(
    prompt: str,
    selection: list[dict[str, Any]] | None = None,
) -> str:
    """Generate Roblox Studio 3D model JSON or selected-object modifications."""
    prompt = prompt.strip()
    if not prompt:
        raise ValueError("prompt is required.")

    user_message = f"""User request:
{prompt}

Selected objects:
{_selection_context(selection)}
"""

    client = anthropic.Anthropic(api_key=_get_api_key())
    message = client.messages.create(
        model=_get_model(),
        max_tokens=_get_max_tokens(),
        system=SYSTEM_PROMPT,
        messages=[{"role": "user", "content": user_message}],
    )

    return _extract_json(_message_text(message))


@mcp.tool()
def server_info() -> dict[str, Any]:
    """Return configuration metadata for this MCP server."""
    return {
        "name": MCP_NAME,
        "model": _get_model(),
        "has_api_key": bool(os.getenv("ANTHROPIC_API_KEY", "").strip()),
        "max_tokens": _get_max_tokens(),
    }


if __name__ == "__main__":
    mcp.run()
