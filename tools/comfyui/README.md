# ComfyUI tools for making Paper Folk

These run on your own ComfyUI server, for free. They use the app's ComfyUI provider and
built-in workflows. They're for making Paper Folk, and don't ship to users.

| Tool | What it makes |
| --- | --- |
| `prompt_test.py` | Each photo × prompt × workflow, with a contact sheet per workflow and the time each picture took. Use it when a model or a prompt changes. |
| `idea_thumbnails.py` | A before/after picture for each built-in idea and card style, from one sample photo. |
| `make_family.py` | A fictional family from `cast.json`: a portrait of each person from their description, then every photo of them from that portrait, so their face stays the same. |

The tools share these options:

- `--url http://tower.tailec806.ts.net:8188` (or `COMFYUI_URL`).
- `--overrides FILE`: a JSON file in the Settings format, for a server whose model files have other names.
- `--workflow-file my-flow.json:edit`: adds an API-format workflow of your own.
- `--out`: changes the output folder. The default is `tools/comfyui/out/`, which git ignores.

Every run is resumable, because finished pictures are skipped. A long batch can run overnight through ComfyUI's queue and be restarted.

## What goes into the repo

Paper Folk runs at home for free, so model licences don't limit what you make. The repo is public, though, so pictures that go into it (docs pictures, idea thumbnails, test photos) must not come from uncensored community builds.

`idea_thumbnails.py` refuses to write into the repo with model files from uncensored community builds. `make_family.py` writes only to its output folder: look the pictures over, then copy the ones you want. Never put real people in test data.

## On the RX 6750 XT (tower)

- Each workflow's first run loads its models from the array, which takes 10–15 minutes.
- **FLUX.2 klein** and **Z-Image-Turbo** are stored as fp8 by the built-in workflows. klein in bf16 hit the cap on the second photo in a row; as fp8 a photo takes 45 s warm. Z-Image in bf16 (12.3 GB) hit the 16 GB memory cap twice. The first card back took 15 minutes, including the load, and later ones about 3 minutes each.
- **Qwen-Image 2.1**: tower has the chatrlabs build. That's fine for your own testing, but not for anything that ships.
