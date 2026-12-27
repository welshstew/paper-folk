# AI enhancements

AI image services can take photos from your calendar and change them: add a friendly robot beside the kids, put the family in a wizard school, or repaint a picture as a watercolour. It's optional, it only touches the photos you pick, and you choose photo by photo whether the calendar uses the AI version or the original.

![Before and after: a beach photo, then the same photo with an original robot, a drone and a starry sky added](images/ai-before-after.jpg)

*Made with Google Gemini from the built-in "Space adventure" idea. The face is unchanged; the robot and drone are original designs. (Fictional, AI-generated person.)*

## Set it up

1. **Settings → AI image providers:** switch on a provider, paste its API key (or a local server's address) and click **Test**. API keys are stored on your server and only ever shown masked. You can also set `GEMINI_API_KEY`, `OPENAI_API_KEY`, `BFL_API_KEY`, `XAI_API_KEY` or `OPENROUTER_API_KEY` as container environment variables.
2. **Calendar → options:** tick **Use AI enhancements**, then open **✨ AI**.
3. **Pick photos** and **create a set**: a name, a provider, how many versions of each photo (1–3), and a prompt describing the change. The built-in ideas (Space adventure, Wizard school, Superheroes, 80s rock tour, Pirates, Dinosaur expedition, Watercolour) fill in a prompt for you.
4. **Generate.** For cloud services you're asked first, with how many photos go where and roughly what it costs.
5. **Choose** a version for each photo, or keep the original. The choice is used in the preview and every export. It un-approves that month, so check it again before finalising. Untick **Use AI enhancements** at any time to put every original back.

## Providers

| Provider | Runs | About per image | Good at |
| --- | --- | --- | --- |
| Google Gemini (Nano Banana) | Cloud | $0.05 | Keeping people recognisable; natural edits |
| OpenAI (GPT Image) | Cloud | $0.06 | Following detailed instructions |
| Black Forest Labs (FLUX) | Cloud | $0.04 | Changing one part of a photo and leaving the rest |
| xAI (Grok Imagine) | Cloud | $0.04 | Playful themes and characters; quick |
| OpenRouter (many models, one key) | Cloud | $0.01–0.08, by model | Trying several models with one key and one bill |
| Local server (OpenAI-compatible) | Your server | Free | Privacy: nothing leaves home |
| ComfyUI | Your server | Free | Privacy, your own models and workflows; see the [ComfyUI guide](comfyui.md) |

**xAI (Grok Imagine):** create a key at [console.x.ai](https://console.x.ai) and add credits. It uses `grok-imagine-image-2.0` by default (`grok-imagine-image` is cheaper). xAI bills the photo you send as well as the result, and still charges for requests its moderation blocks, so try a prompt on one photo before a whole set.

**Black Forest Labs (FLUX):** uses FLUX 3.1 Image by default, which keeps the photo's size and shape. `flux-3-image-klein` is the cheapest; the older `flux-kontext-pro` and `flux-kontext-max` still work.

**Google Gemini:** `gemini-nano-banana-3` (Nano Banana 3, December 2026) is the newest and sharpest. Nano Banana 2.1 stays the default because it costs less.

**OpenRouter:** one key at [openrouter.ai](https://openrouter.ai/settings/keys) (buy credits first) reaches image models from Google (Nano Banana), OpenAI, Black Forest Labs (FLUX), ByteDance (Seedream 5.5), Qwen (Qwen Image 3) and xAI, at about each maker's own price. Pick the model in Settings. Each model keeps its maker's content rules. Give the key a credit limit when you create it, so it can't spend more than you choose. Set `OPENROUTER_API_KEY` to supply the key from the environment.

Prices are rough list prices for one edit at about 2K resolution (Nov 2026). A calendar with 13 photos × 2 versions is about 26 images.

**Local server:** anything offering the OpenAI `/v1/images/edits` API works, for example [stable-diffusion.cpp](https://github.com/leejet/stable-diffusion.cpp)'s `sd-server` (it can drive AMD cards such as an RX 5700 XT through Vulkan), LocalAI or Unsloth. Expect minutes per photo on an 8 GB card; the app sends 1024 px photos to local servers to keep memory use down.

**ComfyUI:** if you already run [ComfyUI](https://github.com/comfyanonymous/ComfyUI), switch on **ComfyUI** and enter its address. Paper Folk runs a workflow there for each photo: FLUX.2 klein 4B by default (Apache 2.0), or Qwen-Image 2.1, or one you import. Settings lists the model files each workflow needs and where to download them. The [ComfyUI guide](comfyui.md) covers set-up, your own workflows and AMD cards.

**On a laptop or PC with an NVIDIA card:** [`deploy/local-gpu`](../deploy/local-gpu/README.md) sets up the whole thing: it builds `sd-server` for your card, downloads the open Qwen-Image-Edit model and starts the calendar with the Local server provider already pointed at it. Setting `LOCAL_AI_URL` on the calendar container does the same for any other server.

## What they allow

| | Cloud services | Local server |
| --- | --- | --- |
| **Film, TV and game characters by name** ("Darth Vader", "Elsa") | Usually **refused**. In an August 2026 test of 848 images, services refused named characters 42–92% of the time, and the same request can work once and fail the next. Close descriptions are refused too: our own request to Gemini for "a gold protocol droid and a small round astromech" was blocked as *prohibited content*. | Not filtered, but copyright still applies to what you print and share. |
| **An original look in a genre** (a retro robot, a magical school, an 80s rock tour) | **Works.** Describe the feel, costumes and setting in your own words. | Works. |
| **Real celebrities** | **Don't.** It makes a fake photo of a real person. | **Don't.** |
| **Your own family, including children** | Ordinary edits are fine, but the photos are sent to the provider: read their data-use terms first. | Photos stay on your server. |
| **Printing** | Online printers can refuse artwork that copies characters or brands. | Same. |
| **Marks** | Google adds an invisible SynthID watermark; OpenAI images carry a C2PA content credential. | Depends on the model. |

Even with an original prompt, results can drift towards a famous look. In our test, a "magical school" prompt produced a candle-lit hall and red-and-gold scarves that strongly recall a well-known film series. Look at each version before you print or share it.

## Cards

Playing cards, Trump Cards, Pairs and birthday cards can use AI too, once a provider is switched on in Settings.

- **One card:** click the card, open **AI look**, choose a style or write your own prompt, and click **Make AI version**. The card shows the first new version straight away; click **Original** or another version to change it.
- **Every card:** **AI look for every card** in the side panel gives every card with a photo the same style. You're told how many photos go to which service, and roughly what it costs, before anything is sent.
- **Styles:** for Trump Cards, Comic-book action, Trading-card shine, Superhero, Sports star and Film poster; for playing cards, Royal portrait, Jester and Vintage engraving; for Pairs, Cartoon, Storybook, Pop art and Pencil sketch; for birthday cards, Superhero, Pirate, Party, Oil painting and Cartoon.
- **Pairs:** click a photo card to give it a look. Name cards have no photo, so they keep their plain style. For a harder game, give only one card of each pair a look.
- **Birthday cards:** click a photo on the card (or the inside photo) and open **AI look**, or use **AI look for every photo** in the side panel.
- **The back:** choose a back photo first (click the back card), then give it a look such as **Art-deco pattern**, for example from a photo of the dog.
- A version belongs to the photo it was made from. Pick a different photo for the card and the card shows that photo; pick the first photo again and the version comes back.
- For "Baby Bob" and "Pirate Bob" in one Trumps deck, use **Add another card** and give each card its own photo or look.

## Prompt tips

- Say what to add or change, then **"Keep every face exactly the same."** It noticeably helps keep people recognisable.
- Describe things in your own words instead of naming characters.
- Group photos that suit the same idea into one set (the beach photos, the Christmas ones) so the calendar looks consistent.
- Make two or three versions and pick the best; results vary from run to run.
- If a request is declined, the set shows which photos failed. Reword the prompt and generate again.
