import os

from dotenv import load_dotenv, find_dotenv
load_dotenv(find_dotenv(usecwd=True))

import click
import yaml
from PIL import Image
from google import genai
from google.genai import types

from ai_draw.common import (
    SYSTEM_RULES, REPLICATE_UPSCALER_MODEL,
    clean_multiline_string, safe_makedirs, run_upscale,
)

GEMINI_MODEL = "gemini-nano-banana-3"

IMAGE_SIZES = ("1K", "2K", "4K", "8K")

# USD per 1M tokens (paid tier, standard): input, text + thinking output, image output.
# Source: Gemini API pricing page, December 2026. Costs are computed from the token
# counts the API reports for each request; models not listed get no cost figure.
TOKEN_PRICES = {
    "gemini-nano-banana-3":        (1.50, 7.50, 30.00),
    "gemini-nano-banana-2.1":      (1.50, 7.50, 30.00),
    "gemini-3.1-flash-image":      (0.50, 3.00, 60.00),
    "gemini-3.1-flash-lite-image": (0.25, 1.50, 30.00),
    "gemini-3-pro-image":          (2.00, 12.00, 120.00),
}

TOKEN_KINDS = ("input", "thinking", "text", "image")


def _usage_tokens(response) -> dict[str, int]:
    """Split the reported token usage into input, thinking, text and image output."""
    um = response.usage_metadata
    if not um:
        return {}
    image = sum(
        d.token_count or 0
        for d in (um.candidates_tokens_details or [])
        if getattr(d.modality, "value", d.modality) == "IMAGE"
    )
    return {
        "input": um.prompt_token_count or 0,
        "thinking": um.thoughts_token_count or 0,
        "text": max((um.candidates_token_count or 0) - image, 0),
        "image": image,
    }


def _token_costs(model: str, tokens: dict[str, int]) -> dict[str, float] | None:
    """Return USD per token kind, or None if the model has no known prices."""
    prices = TOKEN_PRICES.get(model.removeprefix("models/"))
    if not prices:
        return None
    p_in, p_text, p_image = prices
    rate = {"input": p_in, "thinking": p_text, "text": p_text, "image": p_image}
    return {k: tokens.get(k, 0) * rate[k] / 1_000_000 for k in TOKEN_KINDS}


STYLE_REFERENCE_INTRO = (
    "The following {n} image(s) are STYLE REFERENCES. Draw the new image in exactly "
    "their visual style: same line weight and stroke character, same way of drawing "
    "figures (heads, faces, bodies, limbs), same shading technique, same colour "
    "palette and use of the accent colour, and the same low level of detail. Do not "
    "add costumes, props, textures or realism the references do not have. Do not copy "
    "their content or composition."
)

_SNIPPET = 12  # bytes to show at each end of a binary blob


def _image_part(path: str) -> types.Part:
    with open(path, "rb") as f:
        data = f.read()
    mime = "image/png" if path.lower().endswith(".png") else "image/jpeg"
    return types.Part.from_bytes(data=data, mime_type=mime)


_IMAGE_EXTS = (".jpg", ".jpeg", ".png")

_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


def _ext_for_data(data: bytes) -> str:
    """Return the file extension matching raw image bytes (Gemini returns JPEG)."""
    return ".png" if data[:8] == _PNG_MAGIC else ".jpg"


def _find_existing(base: str) -> str | None:
    """Return an already-generated image for the given base path (without extension)."""
    for ext in _IMAGE_EXTS:
        candidate = base + ext
        if os.path.exists(candidate):
            return candidate
    return None


def _to_jpeg(path: str) -> str:
    """Convert the image at path to JPEG, returning the (possibly renamed) .jpg path.

    Keeps the whole pipeline consistent: the upscaler returns PNG, which is
    re-encoded to JPEG so generated and upscaled files share the .jpg format.
    """
    target = os.path.splitext(path)[0] + ".jpg"
    with Image.open(path) as img:
        rgb = img.convert("RGB")
    rgb.save(target, format="JPEG", quality=95)
    if target != path:
        os.remove(path)
    return target


def _blob_repr(data: bytes) -> str:
    """Return a short human-readable snippet of binary data."""
    n = len(data)
    if n <= _SNIPPET * 2:
        return data.hex()
    return f"{data[:_SNIPPET].hex()} ... {data[-_SNIPPET:].hex()} ({n} bytes)"


def _debug_part(part, label: str) -> None:
    if hasattr(part, "text") and part.text is not None:
        click.secho(f"    {label} text: {part.text!r}", fg="magenta")
    elif hasattr(part, "inline_data") and part.inline_data:
        blob = _blob_repr(part.inline_data.data)
        click.secho(f"    {label} image ({part.inline_data.mime_type}): {blob}", fg="magenta")
    else:
        click.secho(f"    {label}: {part!r}", fg="magenta")


def _debug_contents(contents: list, system_instruction: str) -> None:
    click.secho("\n── DEBUG REQUEST ─────────────────────────────────", fg="magenta")
    click.secho(f"  system_instruction: {system_instruction!r}", fg="magenta")
    for cidx, content in enumerate(contents):
        role = getattr(content, "role", "?")
        parts = getattr(content, "parts", [content])
        click.secho(f"  contents[{cidx}] role={role!r} ({len(parts)} part(s)):", fg="magenta")
        for pidx, part in enumerate(parts):
            _debug_part(part, f"part[{pidx}]")
    click.secho("──────────────────────────────────────────────────\n", fg="magenta")


def _debug_response(response) -> None:
    click.secho("\n── DEBUG RESPONSE ────────────────────────────────", fg="cyan")
    if not response.candidates:
        click.secho("  (no candidates)", fg="cyan")
        click.secho("─────────────────────────────────────────────────\n", fg="cyan")
        return
    for cidx, candidate in enumerate(response.candidates):
        click.secho(f"  candidate[{cidx}] finish_reason={candidate.finish_reason}", fg="cyan")
        for pidx, part in enumerate(candidate.content.parts):
            if hasattr(part, "inline_data") and part.inline_data:
                blob = _blob_repr(part.inline_data.data)
                click.secho(
                    f"    part[{pidx}] image ({part.inline_data.mime_type}): {blob}",
                    fg="cyan",
                )
            elif hasattr(part, "text") and part.text:
                click.secho(f"    part[{pidx}] text: {part.text!r}", fg="cyan")
            else:
                click.secho(f"    part[{pidx}]: {part!r}", fg="cyan")
    click.secho("─────────────────────────────────────────────────\n", fg="cyan")


def run_generation(client, model_name, system_instruction, prompt, output_path,
                   reference_images: list[str] | None = None,
                   aspect_ratio: str = "16:9", temp: float = 0.3,
                   allow_text: bool = False, image_size: str = "1K",
                   debug: bool = False):
    base = os.path.splitext(output_path)[0]
    existing = _find_existing(base)
    if existing:
        click.secho(f"   Skipping: {os.path.basename(existing)}", fg="yellow")
        return None, existing

    safe_makedirs(output_path)

    ref_parts = []
    for ref_path in (reference_images or []):
        if os.path.exists(ref_path):
            ref_parts.append(_image_part(ref_path))
        else:
            click.secho(f"   Warning: reference image not found: {ref_path}", fg="yellow")

    parts: list = []
    if ref_parts:
        # Without this label the model has to guess what the images are for
        parts.append(types.Part.from_text(text=STYLE_REFERENCE_INTRO.format(n=len(ref_parts))))
        parts.extend(ref_parts)

    # Embed hard constraints directly in the user turn so the model cannot ignore them
    # Aspect ratio and size are API parameters (image_config), not prompt text
    text_rule = (
        "Symbols, mathematical operators, and labels ARE allowed and required as described."
        if allow_text else
        "ABSOLUTELY NO text, letters, digits, symbols, or writing of any kind in the image."
    )
    user_text = (
        f"STRICT REQUIREMENT — violating it invalidates the image: {text_rule}\n\n"
        f"Subject: {clean_multiline_string(prompt)}"
    )
    parts.append(types.Part.from_text(text=user_text))

    # All parts must be in a single Content so the model sees them as one user turn
    contents = [types.Content(role="user", parts=parts)]

    if debug:
        _debug_contents(contents, system_instruction)

    try:
        response = client.models.generate_content(
            model=model_name,
            contents=contents,
            config=types.GenerateContentConfig(
                system_instruction=system_instruction,  # preserve newlines for readability
                temperature=temp,
                response_modalities=["IMAGE", "TEXT"],
                image_config=types.ImageConfig(
                    aspect_ratio=aspect_ratio,
                    image_size=image_size,
                ),
            ),
        )
        if debug:
            _debug_response(response)
        # Tokens are billed even if the response carries no image
        tokens = _usage_tokens(response)
        if response.candidates:
            for part in response.candidates[0].content.parts:
                if hasattr(part, "inline_data") and part.inline_data:
                    actual_path = base + _ext_for_data(part.inline_data.data)
                    with open(actual_path, "wb") as f:
                        f.write(part.inline_data.data)
                    return tokens, actual_path
        return tokens, None
    except Exception as e:
        click.secho(f"   Error: {e}", fg="red")
    return None, None


@click.command()
@click.option("--api-key", envvar="GEMINI_API_KEY", required=True, help="Gemini API key.")
@click.option("--input-yaml", "-f", type=click.Path(exists=True), required=True, help="Path to prompts YAML file.")
@click.option("--output-dir", "-d", default="output", show_default=True, help="Output directory for generated images.")
@click.option("--global-temp", "-t", type=float, default=0.3, show_default=True, help="Default generation temperature.")
@click.option("--model", "-m", envvar="GEMINI_MODEL", default=GEMINI_MODEL, show_default=True, help="Gemini model name.")
@click.option("--aspect-ratio", "-a", default="16:9", show_default=True, help="Output aspect ratio passed to the API, e.g. 16:9, 9:16, 1:1, 21:9.")
@click.option("--image-size", "-s", envvar="GEMINI_IMAGE_SIZE", type=click.Choice(IMAGE_SIZES), default="1K", show_default=True, help="Native output resolution (1K ≈ 1344px long side at 16:9; 8K only on gemini-nano-banana-3).")
@click.option("--width", "-W", type=int, default=None, help="Target width in pixels. Triggers upscaling via Replicate if the generated image is smaller.")
@click.option("--height", "-H", type=int, default=None, help="Target height in pixels. Triggers upscaling via Replicate if the generated image is smaller.")
@click.option("--upscaler-model", "-u", envvar="REPLICATE_UPSCALER_MODEL", default=REPLICATE_UPSCALER_MODEL, show_default=True, help="Replicate upscaler model ID.")
@click.option("--upscaler-token", envvar="REPLICATE_API_TOKEN", default=None, help="Replicate API token for upscaling. Falls back to REPLICATE_API_TOKEN env var.")
@click.option("--reference-images", "-R", multiple=True, type=str, envvar="GEMINI_REFERENCE_IMAGES", help="Global reference images for style consistency (repeatable; env var: comma-separated paths).")
@click.option("--system-prompt-file", "-p", envvar="GEMINI_SYSTEM_PROMPT_FILE", type=click.Path(exists=True), help="Path to a text file that replaces the built-in system prompt.")
@click.option("--debug", is_flag=True, default=False, help="Print raw API request and response (binary blobs truncated).")
@click.option("--upscale-only", is_flag=True, default=False, help="Skip generation; upscale already-existing output images only. Requires --width and/or --height.")
def main(api_key, input_yaml, output_dir, global_temp, model, aspect_ratio, image_size,
         width, height, upscaler_model, upscaler_token, reference_images, system_prompt_file, debug, upscale_only):
    """Generate images using the Gemini API from a YAML prompt file."""
    if len(reference_images) == 1 and "," in reference_images[0]:
        reference_images = [p.strip() for p in reference_images[0].split(",")]

    if system_prompt_file:
        with open(system_prompt_file, "r", encoding="utf-8") as f:
            system_instruction = f.read().strip()
    else:
        system_instruction = SYSTEM_RULES.strip()

    client = genai.Client(api_key=api_key)

    with open(input_yaml, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f)

    yaml_dir = os.path.dirname(os.path.abspath(input_yaml))
    total_tokens = dict.fromkeys(TOKEN_KINDS, 0)
    requests = 0
    upscale_total = 0.0

    for i, item in enumerate(data.get("images", [])):
        current_ratio = item.get("aspect_ratio", aspect_ratio)
        current_width = item.get("width", width)
        current_height = item.get("height", height)
        current_upscaler = item.get("upscaler_model", upscaler_model)
        filename = item.get("filename") or f"image_{i:03d}.png"
        final_output_path = os.path.join(output_dir, filename)
        base_output = os.path.splitext(final_output_path)[0]

        local_refs = [os.path.join(yaml_dir, r) for r in item.get("reference_images", [])]
        all_refs = list(reference_images) + local_refs

        click.echo(
            f"({i+1}) refs={len(all_refs)} -> {os.path.basename(final_output_path)}",
            nl=False,
        )

        if upscale_only:
            actual_path = _find_existing(base_output)
            if not actual_path:
                click.secho(f" [skip: not found]", fg="yellow")
                continue
        else:
            tokens, actual_path = run_generation(
                client, model, system_instruction, item.get("prompt"),
                final_output_path, all_refs, current_ratio,
                item.get("temperature", global_temp),
                item.get("allow_text", False),
                item.get("image_size", image_size),
                debug=debug,
            )
            if tokens:
                requests += 1
                for k in TOKEN_KINDS:
                    total_tokens[k] += tokens.get(k, 0)
                click.secho(f" [{_format_request_cost(model, tokens)}]", fg="cyan", nl=False)

        if (upscaler_token and current_upscaler and (current_width or current_height)
                and actual_path and os.path.exists(actual_path)):
            upscale_cost = run_upscale(
                upscaler_token, current_upscaler, actual_path,
                current_width, current_height,
            )
            upscale_total += upscale_cost
            if upscale_cost > 0:
                # Upscaler returns PNG; convert back to JPEG for a consistent format
                actual_path = _to_jpeg(actual_path)
                click.secho(f" [+~{upscale_cost:.3f}$]", fg="cyan", nl=False)

        click.echo("")

    _print_cost_summary(model, requests, total_tokens, upscale_total)


_TOKEN_LABELS = {"input": "in", "thinking": "think", "text": "text", "image": "img"}


def _format_request_cost(model: str, tokens: dict[str, int]) -> str:
    """One-line cost of a single request, e.g. '0.0421$ · in 3698 · think 357 · img 1120 tok'."""
    counts = " · ".join(
        f"{_TOKEN_LABELS[k]} {tokens[k]}" for k in TOKEN_KINDS if tokens.get(k)
    )
    costs = _token_costs(model, tokens)
    if costs is None:
        return f"{counts} tok, no price for {model}"
    return f"{sum(costs.values()):.4f}$ · {counts} tok"


def _print_cost_summary(model: str, requests: int, tokens: dict[str, int],
                        upscale_total: float) -> None:
    click.echo("-" * 48)
    costs = _token_costs(model, tokens)
    click.echo(f"{model}: {requests} request(s), cost from reported token usage")
    for k in TOKEN_KINDS:
        if tokens[k] or k != "text":
            cost = f"{costs[k]:9.4f}$" if costs else "        n/a"
            click.echo(f"  {k:<9}{tokens[k]:>9} tok {cost}")
    if upscale_total:
        click.echo(f"  upscaling (Replicate, estimate) {upscale_total:9.4f}$")
    if costs is None and requests:
        click.secho(f"Total: unknown, no token prices for {model} (add it to TOKEN_PRICES)",
                    fg="yellow", bold=True)
    else:
        gemini_total = sum(costs.values()) if costs else 0.0
        click.secho(f"Total: {gemini_total + upscale_total:.4f}$", fg="green", bold=True)
    click.echo("-" * 48)
