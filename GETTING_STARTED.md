# Shorts Studio: local setup guide

This guide explains how to download, run, and use Shorts Studio from GitHub. The app runs on your own computer; it does not need a hosting account or Python packages.

## What you need

- Python 3.9 or newer.
- A modern browser such as Chrome or Edge for animated previews and browser recording.
- An internet connection only for optional Gemini/OpenAI and stock-footage integrations.
- FFmpeg is required for Blender and funny-ranking MP4 exports; browser-recording MP4 conversion uses it too. HyperFrames and ComfyUI are optional.

## 1. Download the project

Install Git if it is not already installed, then clone the repository. Replace the example URL with the repository's **Code → HTTPS** URL on GitHub:

```powershell
git clone https://github.com/OWNER/REPOSITORY.git
cd REPOSITORY
```

Alternatively, choose **Code → Download ZIP** on GitHub, extract the archive, and open a terminal in the extracted project folder. That folder should contain `shorty.py` and `index.html`.

## 2. Start the local server

In the project folder, run:

```powershell
python shorty.py
```

If `python` is not recognized on Windows, try:

```powershell
py shorty.py
```

On macOS or Linux, try `python3 shorty.py` if `python` is not recognized. The app prints its local address when the server starts.

Open [http://127.0.0.1:8765](http://127.0.0.1:8765) in your browser. Keep the terminal open while using the app. To stop the server, return to that terminal and press **Ctrl+C**.

The server binds to `127.0.0.1`, which makes it accessible from your computer, not other computers on your network. To use a different local port, set `SHORTS_PORT` before starting:

```powershell
$env:SHORTS_PORT = "8080"
python shorty.py
```

Then open `http://127.0.0.1:8080`.

## 3. Create and export a Short

1. Enter an explainer topic and an optional **Master prompt for your AI story agent**. The default visual direction is **Reference CGI**. Select **Ollama on this computer** to draft English narration and shot plans without an API key.
2. Select **Create my storyboard**. Each scene has narration, visual/camera/animation notes, a named 3D hero object, and an editable still-image prompt for that object. Review the facts and prompts before making images. Without Ollama, the app creates a basic local starter storyboard.
3. For a 3D object, start ComfyUI, select a local image checkpoint in **API & Tools**, generate the object's reference image on the scene card, then create its GLB with local TripoSR. Use CPU mode on the GTX 1050 Ti if GPU memory runs out. You can instead upload your own image.
   Explainer storyboards use four connected beats—hook, setup, mechanism, answer—and are timed to the exact duration you selected. Click **Generate narration audio locally** to make and listen to a free Windows Speech voiceover before rendering. Without a voice file, the MP4 has on-screen captions but no spoken narration.
4. The top canvas is a lightweight animatic, not the actual Blender render. Use the controls to check rough timing and captions.
5. Choose an export:
   - **Record WebM** records the preview in your browser and downloads a WebM file. YouTube accepts WebM uploads; no extra software or API key is needed.
   - **Record MP4** records the preview and converts it with FFmpeg. If FFmpeg is unavailable, the app explains the issue and offers the WebM recording instead.
   - For the reference-style CGI MP4, choose **Render cinematic 3D MP4 locally**. When rendering finishes, the video appears in the built-in player so you can review it before using **Download MP4**.
   - **Create editable HTML** saves a separate HTML project. HyperFrames is optional and is needed only if you want to turn that HTML composition into an MP4.
5. Generated images and exported compositions are saved in the project's `outputs/` folder.

### Reference-style local 3D render

Choose **Blender cinematic 3D CGI**, then in **Video render & export** use **Fast draft · 540 × 960 · 24 fps** to check timing/framing. Choose **Balanced · 720 × 1280 · 24 fps** for a sharper pass; select **Final · 1080 × 1920 · 30 fps** only after approving the storyboard. Fast draft also lowers Eevee samples and disables depth of field, so it is substantially faster. Keep the topic at 20–30 seconds to reduce frame count. Set your channel name in the watermark field. The renderer builds the blue grid set, studio lighting, camera motion, captions, and simple procedural props. For higher-detail shots, optionally enter a local path to a centered `.glb` or `.gltf` model/scene. One supplied model is reused across scenes and replaces the built-in hero prop; for the reference's character-and-axe detail, use a single model/scene containing both. The included procedural objects are placeholders and do not create a fully photoreal human or physically simulated destruction automatically. FFmpeg is required for the final MP4.

## API & Tools settings

These are optional. The storyboard preview and WebM export work without API keys. Provider access, quotas, and billing depend on the provider's current policies and your account.

### Ollama: local story agent (no API key)

Ollama is already located at `H:\Apps\Ollama\ollama.exe` on this computer. Keep its local service running and make sure the `qwen3:4b` model is present. In PowerShell, run `H:\Apps\Ollama\ollama.exe list`; if the model is missing, run `H:\Apps\Ollama\ollama.exe pull qwen3:4b`. The app sends prompts to Ollama at `127.0.0.1:11434`. If Ollama says that port is already in use, its service is already running—do not start a second server. Choose **Ollama on this computer** in the studio. Qwen3 4B is about 2.5 GB and runs locally; generation speed and writing quality are limited by the laptop.

### Gemini: optional hosted script and image generation

1. Create an API key in [Google AI Studio](https://aistudio.google.com/apikey).
2. In Shorts Studio, open **API & Tools** and enter the key under **Google Gemini**.
3. Create a storyboard or generate a keyframe.

The app stores the key in that browser's local storage and sends it to the local app server only when a Gemini feature is used. Google handles the API request; image-generation models may require billing. The local ComfyUI route does not use this key.

### OpenAI: storyboard generation

1. Create an OpenAI API key in your OpenAI account.
2. Open **API & Tools**, choose **OpenAI API**, enter the key and model, and save the settings.
3. Create a storyboard in the studio.

OpenAI access, model availability, pricing, and usage limits depend on your account and current OpenAI terms.

### Stock clips: Pexels or Pixabay

1. Create an API key with [Pexels](https://www.pexels.com/api/) or [Pixabay](https://pixabay.com/api/docs/).
2. Enter the key for that provider under **API & Tools**.
3. Search from **Find stock footage**.

Results link to their source pages and creator information. Check the applicable license and attribution requirements before publishing. API access and rate limits are controlled by each provider.

### Local image generation: ComfyUI

The scene cards can generate a still image from the agent's object prompt with a built-in local workflow. This does not need an API key or custom workflow JSON.

1. Start the local ComfyUI app at `http://127.0.0.1:8188` and keep it running.
2. Put a compatible Stable Diffusion 1.5 checkpoint file in `H:\Apps\ComfyUI\ComfyUI_windows_portable\ComfyUI\models\checkpoints` and restart ComfyUI if it was already open. The model card provides `v1-5-pruned-emaonly.safetensors` as a lower-memory inference option; review its OpenRAIL-M terms for your use.
3. In Shorts Studio, open **API & Tools → Visual tools**, choose **Low VRAM**, click **Refresh ComfyUI models**, select the checkpoint, then save.
4. On each scene card, review/edit **3D object image prompt**, then choose **Generate object image locally (ComfyUI)**. The image appears in the card; choose **Create 3D model from image** to send it to TripoSR.

The built-in workflow generates one 512×512 image at a time. It may run slowly on the GTX 1050 Ti 4 GB. A compatible model checkpoint is required; no ComfyUI API key is used.

### Local image-to-3D: TripoSR

Install the free [TripoSR project](https://github.com/VAST-AI-Research/TripoSR) in its own Python environment (the existing README has Windows commands). PyTorch's current Windows support does not include this computer's Python 3.15; ComfyUI's embedded Python 3.12 already has CUDA PyTorch, but its minimal runtime lacks `venv`. If installing a separate runtime, use a supported Python 3.13 build under `H:\Apps\Python313`, then follow the README. In **API & Tools → Visual tools**, set the TripoSR project folder and that environment's `python.exe`, choose CPU-safe mode, and save. The generated GLB is assigned to its scene and can be used by the Blender render. Initial setup downloads model weights; first generation can take a while. The output is an approximate static mesh: it will not automatically rig a character or animate its limbs.

### Local video generation: ComfyUI

ComfyUI is optional and runs on your own computer. You need a working ComfyUI installation, a compatible video workflow and model, and enough local hardware for that model. Model downloads and inference may require substantial disk space, memory, and processing time.

1. Start ComfyUI and keep it running. Its usual local address is `http://127.0.0.1:8188`.
2. Export a workflow in ComfyUI's **API format**. The workflow's text-prompt field must contain the placeholder `{{PROMPT}}`.
3. In Shorts Studio, open **API & Tools**, test the ComfyUI connection, and choose the workflow JSON file.
4. Choose **Generate video clip**. Shorts Studio submits the selected scene's visual description to your local ComfyUI server and checks for its output.

Workflows and model setups differ; use a workflow compatible with the models and custom nodes you have installed. ComfyUI is optional, so you can still create an animated preview and record it without ComfyUI.

### FFmpeg: convert WebM recordings to MP4

Install FFmpeg using the instructions for your operating system at [ffmpeg.org](https://ffmpeg.org/download.html), and make sure the `ffmpeg` command is available in your terminal's `PATH`. Blender renders PNG frames and FFmpeg encodes them into H.264 MP4; ranking export also requires FFmpeg. Browser Record MP4 uses it as well.

### HyperFrames: optional editable-composition rendering

HyperFrames is not required to run the app. To install its CLI, first install Node.js, then run:

```powershell
npm install -g hyperframes
```

Restart Shorts Studio after installation. **Create editable HTML** saves the editable composition whether or not HyperFrames is available; if the CLI is detected, the app also tries to render an MP4. For the reference CGI video, use the separate Blender render control instead. HyperFrames is optional.

## Troubleshooting

- **The browser cannot connect:** Confirm the terminal is still running the server and open the exact address printed there. This project defaults to port 8765. If Windows denies that port, set `SHORTS_PORT` to a different available port and restart.
- **`python` is not recognized:** Try `py shorty.py` on Windows or `python3 shorty.py` on macOS/Linux. Install Python if none of those commands works.
- **A generated video will not play in the preview:** The local ComfyUI workflow may save an image or an unsupported video format rather than an MP4/WebM. Check the workflow's output node and ComfyUI queue.
- **A provider request fails:** Check the API key, account/model access, network connection, provider quota, and current provider terms. The local starter storyboard and browser WebM recorder do not use those providers.
- **MP4 export is unavailable:** Install FFmpeg and restart the local app, or use the downloaded WebM for browser exports. Blender and ranking MP4 renders require FFmpeg.
- **HyperFrames is not installed:** This is not a Blender-render error. The editable HTML composition is still saved; use the separate Blender render control for the CGI MP4.

## Privacy and publishing

Shorts Studio is intended for use on a trusted local computer. Do not expose its local server to the public internet or use API keys in a shared browser profile. API keys saved in browser local storage are available to that browser profile. The app does not upload generated files to YouTube.

Review generated narration for accuracy, check licenses and attribution for any stock assets, and confirm the final video's quality and platform requirements before publishing.


## Ranking a local source video

1. Select **Funny-moment ranking**, choose a local source file, and confirm you checked its usage rights.
2. Enter 2–5 timestamp ranges in `start-end | note` format (for example `00:12-00:18 | unexpected reaction`). Each moment must be at most 25 seconds and the total at most 60 seconds.
3. Optionally generate a WAV under **Generate local voiceover** on the **API & Tools** page, download it, and select it in the studio's Voiceover field. Click **Render ranking MP4 locally**. FFmpeg crops the selected ranges into a vertical frame, adds ranking labels, mixes voice with source audio, and saves an MP4 in `outputs/`.

The upload is sent to this localhost app and saved in its `outputs/` folder. The app does not fetch the source from YouTube. Verify that you have rights to each source clip and audio before publishing.

## Local speech options

- **Windows built-in Speech:** uses installed Windows voices; no API key or Python package required. Generate a WAV from the **API & Tools** page, then choose that downloaded file in the studio.
- **Piper:** install the local Piper CLI, select the `.onnx` voice model path, and check that voice's model card for permitted use.
- **eSpeak NG:** install locally and ensure `espeak-ng` is on PATH.

The optional integrations are Gemini (one Google API key), Pexels (its API key), and Pixabay (its API key). You need only the keys for hosted integrations you choose. Local FFmpeg, Blender, Piper/eSpeak, and ComfyUI do not use API keys.


## Render the explainer in Blender

Install Blender locally. If `blender` is not on PATH, select **Blender 3D scenes** and enter the full path to `blender.exe`. Create a storyboard, optionally generate/select a voice track, choose Cinematic CGI, review the scene descriptions, and click **Render cinematic 3D MP4 locally**. The local renderer makes a blue-grid studio scene with metallic procedural props, per-scene titles/captions, a moving camera, and lightweight keyframed impact debris. Start with 720p on a laptop; 1080p takes longer. Current built-in prop matching covers axes, projectiles, planets, atoms, phones, crystals, coins, and spheres; other subjects use an abstract prop, so review the storyboard before export.


## Local AI script option

Install Ollama and download a small model such as `qwen3:4b`. Keep Ollama running on its default local server, select **Local AI · Ollama**, and keep the model field set to the model you downloaded. No API key is needed. On a 16 GB laptop, generation may be slower if it falls back to CPU.
