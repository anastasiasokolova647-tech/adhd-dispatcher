"""Render one month of original seasonal backgrounds with the pinned LCM checkpoint."""
import argparse
import calendar
from pathlib import Path

MODEL = "SimianLuo/LCM_Dreamshaper_v7"
REVISION = "a85df6a8bd976cdd08b4fd8f3b73f229c9e54df5"
SEASONS = (
    "deep winter, thick fresh snow and frosted fir", "late winter, frozen water and pale snow",
    "early spring, melting snow and willow catkins", "spring rain and delicate white blossoms",
    "late spring, apple blossom and lush green leaves", "early summer, wildflowers and green hills",
    "midsummer, rich green foliage and lake reeds", "late summer, meadow grasses and ripe berries",
    "early autumn, green and copper leaves", "mid autumn, amber oak and scarlet maple leaves",
    "late autumn, bare trees and wet russet leaves", "early winter, snowfall and evergreen trees",
)
SCENES = (
    "panoramic bay window above a mountain lake, tea and a wool blanket",
    "wooden lakeside dock with the water extending to distant mountains",
    "quiet reading chair beside a rain-streaked window facing an orchard",
    "fern-lined woodland path beside a clear stream",
    "modern cabin with floor-to-ceiling windows overlooking a pine valley",
    "river bend in wide hills with tiny cottages far in the distance",
    "cottage kitchen windowsill with an open novel and a ceramic mug",
    "still lake beneath a mountain ridge with reflections along the shore",
    "covered wooden veranda overlooking wild grasses, knitted blanket and a teapot",
    "low stone bridge in a quiet forest along a small waterfall",
    "loft skylight overlooking a hillside garden with an open book",
    "panoramic view over layered mountains from a rocky trail",
    "window seat in a modest book room facing a wooded slope",
    "softly lit boathouse seen across a calm lake",
    "unoccupied armchair in a glass conservatory facing a woodland garden",
    "winding track and small garden cottage beside a meadow",
    "large window with a wool rug and tea, facing a dramatic cloudscape",
)
LIGHT = (
    "soft morning light", "blue hour before sunrise", "late afternoon sunlight",
    "overcast daylight", "low sun after a shower", "cloud shadows at midday",
    "faint dawn mist", "soft evening twilight", "clear light after sunrise",
)


def prompt_for(month, day):
    i = sum(calendar.monthrange(2024, m)[1] for m in range(1, month)) + day - 1
    scene = SCENES[(i * 7) % len(SCENES)]
    light = LIGHT[(i // 17 + i * 2) % len(LIGHT)]
    return (
        f"Photorealistic editorial photograph, {scene}, {SEASONS[month - 1]}, {light}. "
        "Atmospheric but clear, natural colors, realistic textures, quiet and inviting, "
        "wide horizontal composition, balanced framing, no people, no text, no logos."
    )


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--month", type=int, choices=range(1, 13), required=True)
    parser.add_argument("--day", type=int)
    parser.add_argument("--output", type=Path, required=True)
    options = parser.parse_args()
    total = calendar.monthrange(2024, options.month)[1]
    if options.day is not None and not 1 <= options.day <= total:
        parser.error("Invalid calendar day")

    import torch
    from diffusers import DiffusionPipeline

    torch.set_num_threads(min(4, torch.get_num_threads()))
    pipeline = DiffusionPipeline.from_pretrained(
        MODEL, revision=REVISION, use_safetensors=True, torch_dtype=torch.float32
    ).to("cpu")
    options.output.mkdir(parents=True, exist_ok=True)
    days = [options.day] if options.day is not None else range(1, total + 1)
    for day in days:
        key = f"{options.month:02d}-{day:02d}"
        generator = torch.Generator("cpu").manual_seed(940131 + options.month * 100 + day)
        image = pipeline(
            prompt_for(options.month, day), height=512, width=896,
            num_inference_steps=5, guidance_scale=8, generator=generator,
        ).images[0]
        extrema = image.convert("L").getextrema()
        if extrema[1] - extrema[0] < 30:
            raise RuntimeError(f"Invalid or blank image: {key}")
        image.save(options.output / f"{key}.webp", quality=81, method=6)
        image.resize((560, 320)).save(options.output / f"{key}-small.webp", quality=77, method=6)
        print(key, flush=True)


if __name__ == "__main__":
    main()
