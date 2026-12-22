# ComfyUI

If you run [ComfyUI](https://github.com/comfyanonymous/ComfyUI) on a computer with a graphics card, Paper Folk can do its AI jobs there instead of with a cloud service. It's free per image, and your family photos stay at home.

Paper Folk doesn't need anything installed in ComfyUI. It uses ComfyUI's own web API to send a photo, run a *workflow* and fetch the result.

## Set it up

1. **Settings → AI image providers → ComfyUI:** tick **Use this provider**, enter ComfyUI's address (for example `http://tower:8188`) and click **Test**. The test shows ComfyUI's version and graphics card, and whether the photo-edit workflow is ready. You can also set `COMFYUI_URL` on the Paper Folk container.
2. **Settings → ComfyUI workflows:** open the workflow chosen for **Photo edit**. It lists each model file it needs, whether your server has it, a download link, and the folder in ComfyUI's `models` to put it in.
3. Download the missing files into those folders, then click **Check again**.
4. Use **ComfyUI** like any other provider: in a calendar's **✨ AI** page, and in **AI look** on cards.

Already have a model under another name, such as the FP8 build or a GGUF file? Under **Settings on this server**, choose it instead of the workflow's own file. The same list lets you move a text encoder between the graphics card and the CPU.

## Built-in workflows

| Workflow | Job | Licence | Notes |
| --- | --- | --- | --- |
| FLUX.2 klein 4B | Photo edit (the default) | Apache 2.0 | Small and quick: 4 steps. |
| FLUX.2 klein 9B | Photo edit | FLUX non-commercial | Better faces and detail than 4B, still 4 steps. Bigger: about 18 GB of files. The model file is gated: sign in to Hugging Face and accept the licence first. |
| Qwen-Image 2.1 | Photo edit | Qwen licence | Better at keeping faces and following long prompts, but bigger and slower. |
| Real-ESRGAN x4 | Sharpen for print | BSD-3-Clause | Enlarges to print size. No prompt, so it can't add or change faces. 67 MB; ComfyUI Manager lists it as "RealESRGAN x4". |
| BiRefNet v2 | Cut-out | MIT | Cuts people out cleanly, hair included, with ComfyUI's own background-removal boxes. |
| rembg (ComfyUI essentials) | Cut-out | MIT | For servers with the ComfyUI_essentials custom boxes. Its people model downloads itself the first time. Softer edges. |
| FLUX.2 klein fill | Fill to fit | Apache 2.0 | Extends a photo outwards. Same model files as the klein edit. |
| Qwen-Image 2.1 fill | Fill to fit | Qwen licence | The same with Qwen. Same model files as the Qwen edit. |
| Z-Image-Turbo | Make a picture | Apache 2.0 | Card backs from a description. 8 steps. |

Every built-in idea (Space adventure, Pirates, Watercolour and so on) and every card style works with either one.

The Qwen-Image 2.1 workflow uses the official turbo LoRA. If you prefer a different speed-up LoRA, choose it under **Settings on this server**.

## Sharper prints

AI services, and the edit workflows above, return pictures of about 1 megapixel (1152 × 864 px). That's fine on screen, but on a whole A3 Double page it prints at about 75 DPI and looks soft.

- On a calendar's **✨ AI** page, **Sharp enough to print?** lists the chosen AI versions that would print below 200 DPI on an A4 or A3 Double, with each one's DPI. The **Export** page warns about them too.
- **Sharpen for print** runs the Sharpen-for-print workflow on each one and makes a 4200 px copy, A3 Double's print size. The copy is chosen in place of the version, and its month needs approving again. The version itself stays, so you can choose it again.
- Photos from your library are already used at full size, so only AI versions are listed.

Tested on the RX 6750 XT: about 75 seconds a photo with Real-ESRGAN, including loading the model.

## Cut-out face stickers

The **Vistaprint upload pack** (Export page) has **Add cut-out face stickers too** once a cut-out workflow is ready. Next to the round faces, the pack then has a `stickers/` folder: each birthday face cut out from its background, with a white edge like a die-cut sticker, named by date the same way. Drop one onto its date square in Vistaprint's designer instead of the round face. If a face can't be cut out, the pack is still made and tells you which faces have no sticker.

About 2 seconds a face on the RX 6750 XT with rembg.

## Fill to fit

On a Double page every photo fills its space and the rest is cut off. A landscape photo in one of the tall spaces of a two-photo month loses about 40% of itself, and a portrait photo on a one-photo month loses half, heads first.

- On a Double calendar's **✨ AI** page, **Photos cropped a lot** lists every photo that loses a third or more, with how much. The **Export** page warns about them too.
- **Fill to fit** (one photo, or all of them) pads each photo to its space's shape and has the Fill-to-fit workflow make up the new edges. Paper Folk then puts the photo itself back over the middle at full size, blended over a thin strip, so nothing in the photo changes: only the edges are new.
- The filled copy is chosen in place of the photo. **Cropped** chooses the photo (or the AI version it was filled from) again; the filled copy stays.
- A photo is never made more than 2½ times as wide or tall.

Check the new edges before printing: the model can add odd things at the very edge of a busy scene. The prompt asks for no new people.

## Card backs

Playing cards, Trump Cards and Pairs have **AI art for the back** under **Card options** once a Make-a-picture workflow is ready. Pick an idea (Art deco, Damask, Retro shapes, Stars and moons, Botanical, Tartan, Dinosaurs, Seaside) or describe your own, then **Make back art**. Each one made is kept beside the form; click one to use it, or ✕ to delete it. **Back → AI art** switches between it and the pattern or photo.

- Only the description is sent, never a photo.
- **The same either way up** (on by default) turns the top half round into the bottom half, like a real deck, so no card shows which way up it was dealt. The seam goes on the quietest strip near the middle, so it doesn't cut through shapes. A busy all-over pattern with no quiet strip is kept as it's made: the model usually draws those symmetrically anyway.
- The description always asks for no text: AI models garble letters.

Tested on the RX 6750 XT: a card back takes about 3 minutes once Z-Image-Turbo is loaded (15 minutes for the first one, loading from the array). The built-in workflow stores Z-Image-Turbo as fp8. In bf16 (12.3 GB) it ran out of memory alongside the text encoder with ComfyUI capped at 16 GB. With more memory, set its **weight_dtype** to **default** in Settings for a little more detail.

## Your own workflows

You can import any workflow that runs on your server.

1. In Paper Folk, click **Download for ComfyUI** on a built-in workflow and drag the file into ComfyUI, or start from your own.
2. Give the boxes Paper Folk fills in these exact titles (right-click a box → **Title**):

   | Title | Box | Paper Folk puts in | Needed |
   | --- | --- | --- | --- |
   | `PF Image` | Load Image | The photo being changed | For edits |
   | `PF Prompt` | Any text box | The idea, style or your prompt | For edits |
   | `PF Seed` | A sampler or Random Noise | A new seed for each version | No |
   | `PF Size` | A latent, scheduler or resize box | The output width and height | No |
   | `PF Output` | Preview Image or Save Image | Where the result is read from | Yes |

   A **Sharpen for print** or **Cut-out** workflow needs only `PF Image` and `PF Output` (and `PF Size` for the print size). A cut-out must return a picture with a transparent background.

   A **Fill to fit** workflow also needs `PF Pad` on a **Pad Image for Outpainting** box: Paper Folk sets how far to pad each side. A **Make a picture** workflow needs `PF Prompt` and `PF Output`, and `PF Size` for the card's shape.

   Several boxes can share a title, and each one gets the value.
3. In ComfyUI choose **Workflow → Export (API)**. The normal **Save** format won't import.
4. **Settings → ComfyUI workflows → Import a workflow:** choose the file, name it and say what it's for. Paper Folk checks it against your server straight away and lists any missing models or custom boxes.

Paper Folk never installs custom boxes or models on your server. Custom boxes run code, so install them yourself with ComfyUI Manager, and only if you trust them.

## Privacy

- Photos are uploaded to ComfyUI's **temp** folder (`temp/paper-folk`). ComfyUI empties that folder when it starts.
- The built-in workflows end in **Preview Image**, so results aren't saved in ComfyUI's `output` folder. If an imported workflow uses **Save Image**, its results stay on the server.
- Paper Folk talks only to the ComfyUI address you entered. If ComfyUI sits behind a proxy that needs a token, put it in **API key**.

## AMD graphics cards

Tested on an **RX 6750 XT (12 GB, RDNA 2)** in an Unraid server, with ComfyUI on ROCm:

- **Set `HSA_OVERRIDE_GFX_VERSION=10.3.0`** on ComfyUI's container for RDNA 2 cards (RX 6000 series). RDNA 3 and 4 cards (RX 7000 and 9000) are supported by ROCm directly and don't need it.
- **Cap ComfyUI's memory** (for example `--memory=16g` in the container's extra parameters). Then a model that doesn't fit restarts ComfyUI instead of freezing the whole server. Paper Folk reports "Could not reach ComfyUI" for that photo, and the next one carries on.
- **Keep models on an SSD.** Loading Qwen-Image 2.1 from the Unraid array took about 8 minutes, and the first job after a start took 16 minutes in all.
- **Text encoders on the CPU run in full precision** and use about four times their file size in RAM: `qwen_3_4b` (8 GB) needs about 16 GB. With a 16 GB cap, keep FLUX.2 klein's text encoder on the graphics card (its own setting). The int8 `qwen3vl_8b` encoder for Qwen-Image 2.1 crashed the RX 6750 XT's driver on the card, so that workflow keeps it on the CPU.
- **FP8 models still help.** RDNA 2 has no FP8 maths, so ComfyUI converts on the fly, but the models take half the memory. That's why the built-in FLUX.2 klein and Z-Image-Turbo workflows store their models as fp8 (**weight_dtype** in Settings). In bf16, klein (7.8 GB) and its text encoder (8 GB) together passed a 16 GB cap on the second photo in a row.
- **Measured on the RX 6750 XT with FLUX.2 klein** (the default; 4 steps, 1 megapixel, stored as fp8):
  - First photo after ComfyUI starts: about **5–10 minutes**, mostly loading from a hard disk.
  - Each photo after that: **45 seconds** while the models stay loaded, and up to 5 minutes when ComfyUI has had to swap them out. Faces, glasses and expressions stayed exactly the same in the "Space adventure" and "Watercolour" tests.
  - So a 13-photo calendar with 2 versions each takes about 1–2 hours.
- **Measured with Qwen-Image 2.1** (4 steps, 1 megapixel, text encoder on the CPU):
  - First photo after ComfyUI starts: **16 minutes**, mostly loading the models from a hard disk.
  - Each photo after that: about **8 minutes**. The 4 steps take 75 seconds (18 seconds a step, with the model partly offloaded) and the image decode 1 second. Nearly all the rest is the 8B text encoder on the CPU reading the photo and prompt.
  - So a 13-photo calendar with 2 versions each takes about 3½ hours: start it in the evening. A faster CPU, or a card where the text encoder can stay on the GPU, makes the biggest difference.
- **Z-Image-Turbo** (card backs): 15 minutes for the first, about 3 minutes each after.
