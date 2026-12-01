# Shorts Studio

A local-first YouTube Shorts creator. It includes a 9:16 browser motion preview, script/storyboard builder, optional Gemini and OpenAI APIs, free stock-footage search, local ComfyUI video generation, and browser-based video export.

New here? Follow the [local setup and usage guide](GETTING_STARTED.md).

## Run it

Requires Python 3.9 or newer. No Python packages are needed.

```powershell
python shorty.py
```

Open [http://127.0.0.1:8765](http://127.0.0.1:8765). Press `Ctrl+C` in the terminal to stop the server. The app binds to localhost by default; set `SHORTS_PORT` to choose another port.

## Make a video

1. Enter a topic, write a master prompt for the story agent, and create a storyboard. Choose **Ollama on this computer** for no-key English scripts with narration, camera/animation direction, and one editable 3D-object image prompt per scene.
2. The canvas is a lightweight animatic, not a rendered Blender preview. For the actual CGI Short, choose **Render cinematic 3D MP4 locally** in the Blender controls; the completed MP4 appears in the in-page video player before download.
   The AI explainer uses four fixed story beats (hook, setup, mechanism, answer) and the server normalizes their durations to the selected total.
   Use **Generate narration audio locally** to create and preview a Windows Speech voice track; otherwise the rendered MP4 contains captions but no spoken narration.
3. Use **Record WebM** for a browser-only export; YouTube accepts WebM uploads. **Record MP4** converts the recording with FFmpeg if installed.
4. **Create editable HTML** saves an HTML composition. HyperFrames is optional and is only needed to render that particular HTML project to MP4:

   ```powershell
   npm install -g hyperframes
   ```

   HyperFrames is optional, not a hosted API dependency. The app exports a standalone HTML composition even when the CLI is absent. If rendering fails or HyperFrames is unavailable, browser recording remains the free fallback.

## Optional integrations

- **Gemini:** Optional hosted script/image generation. Image generation may incur charges; use local ComfyUI for no per-image API fees.
- **OpenAI:** Add an OpenAI API key and model on the **API & Tools** page for storyboard generation.
- **Pexels / Pixabay:** Add an API key from the library you want to search. Free API access is subject to each provider's terms and rate limits. Check clip-level license and attribution requirements before publishing.
- **ComfyUI images:** Start ComfyUI at `http://127.0.0.1:8188`. Add an SD 1.5 checkpoint under `ComfyUI/models/checkpoints`, then choose **Refresh ComfyUI models** and save. Scene cards can generate object images locally without an API key or custom workflow. Low VRAM generation uses 512×512 and one image at a time; it may be slow on a 4 GB GTX 1050 Ti.
- **ComfyUI video:** Custom API workflows remain optional and may need more VRAM than this laptop has.
- **FFmpeg / HyperFrames:** FFmpeg is required for Blender PNG-frame encoding and funny-ranking MP4 export; browser-recording MP4 conversion also uses it. HyperFrames is an optional open-source HTML-to-video CLI; no remote HyperFrames API is assumed.

API keys are stored in the current browser's local storage and are sent to the local Python server only when an integration is used. The server forwards them to the selected provider and does not persist them. Use this app only on a trusted local machine/browser profile. Generated files are saved in `outputs/`.

## Notes

- The reference CGI path uses a blue perspective-grid studio, warm/cool product lighting, shallow depth of field, scene-specific framing and camera moves, slow-motion anticipation/impact beats, a top-left channel mark, captions, and keyframed debris. Ollama storyboards include shot visuals, spoken narration, camera direction, animation beats, and sound-design notes. In Blender export controls, search Poly Haven's free CC0 3D library or ask the local model picker to match assets to storyboard scenes. Downloaded models are cached in `assets/polyhaven/` and can be assigned per scene or used as the shared hero model. Poly Haven attribution is displayed in the app. The picker uses local Ollama to rerank matches when available and falls back to matching asset tags; it does not rig characters or synthesize new animations. Imported character rigs and physically accurate destruction are not automatic.
- For image-to-3D, install the free MIT-licensed TripoSR project in its own Python environment. The scene's generated or manual image becomes a local `.glb` assigned to its Blender shot. CPU mode may be slow; first use downloads model weights. TripoSR reconstructs an approximate static mesh, infers unseen sides, and does not rig characters or animate individual limbs.
- Free hosted video-generation APIs and model quotas change frequently. ComfyUI provides a no-per-generation-fee local route when you have compatible hardware and model weights.
- Review generated scripts and assets for factual accuracy, usage rights, and platform requirements before publishing.


## Local workflow options

The workflow panel offers explainer and funny-moment ranking modes, local starter or Gemini scripting, recorded voice files, local TTS engines (Windows Speech, Piper, or eSpeak NG), caption display, and render-path choices. Ranking mode can upload a user-selected source file to the local `outputs/` folder and render 2–5 timestamp ranges to a vertical MP4 with FFmpeg. Use only source media whose rights you have checked. The app does not download videos from YouTube.

### ComfyUI low-VRAM profile

The default ComfyUI profile is **Low VRAM · GTX 1050 Ti**. When queueing an API workflow, the app adjusts common latent/image/video dimensions, caps sampler steps at 10, sets batch size to 1, and lowers tile size for supported tiled VAE nodes. Custom nodes may use different parameter names and will not be changed. Stop ComfyUI and launch it with `python main.py --lowvram --use-split-cross-attention`; on Windows portable installs, append these flags to the NVIDIA launch batch file. If VAE decoding still runs out of memory, add `--cpu-vae` (slower). These launch flags take effect only after restarting ComfyUI.

### Optional API keys

- Google Gemini key: optional script/image generation. A free quota is not guaranteed; check current account pricing before use.
- Pexels key or Pixabay key: optional stock search. You only need a key for the provider you use.
- No API key is needed for Blender, FFmpeg, local TTS, local ComfyUI, or manual export. There is no YouTube upload key in this phase.

For local ranking MP4, install FFmpeg with `ffprobe` available on PATH. Local TTS availability depends on the selected engine and installed voice/model. Piper model terms vary by voice; check its model card before publishing generated speech.


The Blender path renders vertical CGI explainers locally with scene narration, camera angle/movement, animation beats, and sound cue notes. Its Fast draft preset uses 540p/24 fps, 8 Eevee samples, and no depth of field; Balanced uses 720p/24 fps; Final uses 1080p/30 fps. Use Fast draft to check composition on a GTX 1050 Ti, then render only approved storyboards at higher quality. This is a low-cost local pipeline, not a text-to-3D generator; unsupported subjects use abstract stand-ins.


### Local AI scripts (no API key)

Install Ollama, download a small model with `ollama run qwen3:4b`, keep Ollama running, then choose **Local AI · Ollama** in the workflow. The model download uses disk space; generation runs on your computer with no per-request API fee. Check the model license before commercial use.

Scene cards let you review and edit the agent's object prompt, generate an image with local ComfyUI, and pass it to TripoSR for local GLB generation. No API key is needed for those steps. Gemini remains an optional hosted alternative that may be paid.

### Install TripoSR separately on Windows

Keep this environment separate from ComfyUI. Open PowerShell and run:

```powershell
Set-Location H:\Apps
git clone https://github.com/VAST-AI-Research/TripoSR.git
Set-Location H:\Apps\TripoSR
H:\Apps\Python313\python.exe -m venv venv
.\venv\Scripts\python.exe -m pip install --upgrade pip setuptools
.\venv\Scripts\python.exe -m pip install torch torchvision --index-url https://download.pytorch.org/whl/cpu
.\venv\Scripts\python.exe -m pip install -r requirements.txt
```

The TripoSR dependency `torchmcubes` may need C++ build tools on Windows; if installation reports a compiler error, install Visual Studio Build Tools (Desktop development with C++) and rerun the requirements command. The setup and model run require internet for the code/dependencies and initial model weights; generation itself is local and needs no API key. Then enter `H:\Apps\TripoSR` and `H:\Apps\TripoSR\venv\Scripts\python.exe` in **API & Tools → Visual tools**, save, attach a clear object image to a storyboard scene, generate its GLB, and render the video.
