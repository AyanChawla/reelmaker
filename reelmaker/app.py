import json
from pathlib import Path
import gradio as gr
from PIL import Image
import pipeline as pl

def guard(label, fn, *args):
    try:
        return fn(*args)
    except Exception as e:
        raise gr.Error(f"{label}: {e}")

def draft(concept, provider):
    if not concept.strip():
        raise gr.Error("Type a reel concept first.")
    result = guard("Script failed", pl.write_script, concept, provider)
    gr.Info(f"Written by {pl.last_used}")
    return json.dumps(result, ensure_ascii=False, indent=2), None, []

def gallery(paths):
    return [(p, f"Scene {i+1}") for i, p in enumerate(paths)]

def images(script, progress=gr.Progress()):
    folder, paths = guard("Images failed", lambda: pl.make_images(json.loads(script), progress))
    return folder, gallery(paths)

def replace(script, folder, number, upload):
    scenes = json.loads(script)["scenes"]
    i = int(number or 0) - 1
    if not folder or not 0 <= i < len(scenes):
        raise gr.Error("Make images first, then enter a valid scene number.")
    if upload:
        Image.open(upload).convert("RGB").save(Path(folder) / f"v{i}.png")
    else:
        guard("Image failed", pl.make_visual, scenes[i], i, Path(folder))
    return gallery([str(Path(folder) / f"v{n}.png") for n in range(len(scenes))])

def render(script, folder, fast, progress=gr.Progress()):
    if not folder:
        raise gr.Error("Click 'Make images' first.")
    video, saved, note = guard("Build failed",
        lambda: pl.build_reel(json.loads(script), folder, fast, progress))
    return video, f"Saved in {saved}. {note}"

def suggest(provider):
    fresh = guard("Ideas failed", pl.new_ideas, provider)
    gr.Info(f"Ideas from {pl.last_used}")
    return gr.Radio(choices=fresh, value=None)

def use(idea):
    if not idea:
        raise gr.Error("Pick an idea first.")
    return idea, gr.Tabs(selected="create")

with gr.Blocks(title="Reel Maker") as ui:
    gr.Markdown("# Reel Maker")
    provider = gr.Dropdown(list(pl.PROVIDERS), value="Groq Qwen", label="AI model")
    folder = gr.State()
    with gr.Tabs() as tabs:
        with gr.Tab("Create", id="create"):
            concept = gr.Textbox(label="Reel concept", lines=2,
                                 placeholder="How does speculative decoding work?")
            b1 = gr.Button("1. Write script", variant="primary")
            script = gr.Code(label="Script (you can edit it)", language="json", lines=16)
            b2 = gr.Button("2. Make images")
            shots = gr.Gallery(label="Images", columns=7, height=420)
            with gr.Row():
                number = gr.Number(label="Scene to replace", precision=0)
                upload = gr.File(label="Your own image (leave empty to regenerate)",
                                 file_types=["image"], type="filepath")
                b3 = gr.Button("Replace image")
            fast = gr.Checkbox(label="Fast mode (no zoom)")
            b4 = gr.Button("3. Build reel", variant="primary")
            video = gr.Video(label="Your reel", height=640)
            status = gr.Markdown()
        with gr.Tab("Suggest ideas", id="ideas"):
            ideas = gr.Radio(choices=pl.load_ideas()["current"], label="Pick an idea")
            use_btn = gr.Button("Use this idea", variant="primary")
            more_btn = gr.Button("Suggest 5 new ideas")
    ui.load(lambda: gr.Radio(choices=pl.load_ideas()["current"]), None, ideas)
    b1.click(draft, [concept, provider], [script, folder, shots])
    b2.click(images, script, [folder, shots])
    b3.click(replace, [script, folder, number, upload], shots)
    b4.click(render, [script, folder, fast], [video, status])
    more_btn.click(suggest, provider, ideas)
    use_btn.click(use, ideas, [concept, tabs])

ui.queue().launch(inbrowser=True)
