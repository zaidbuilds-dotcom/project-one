"""Run: python check_images.py  -> makes 2 test images in ../ProjectONE-Bench/images and shows the timing."""
import time
 
from image_factory import generate_image, image_ready
from llm_factory import BASE_DIR
 
PROMPTS = {
    "hero": "cinematic photo of a rustic Italian trattoria interior, warm wood tables, candlelight, golden hour, shallow depth of field, no text",
    "pasta": "professional food photography, fresh tagliatelle with black truffle on a dark wooden table, steam, soft window light, no text",
}
 
if __name__ == "__main__":
    if not image_ready():
        raise SystemExit("Add CLOUDFLARE_ACCOUNT_ID and CLOUDFLARE_API_TOKEN to your .env file first.")
    out = BASE_DIR.parent / "ProjectONE-Bench" / "images"
    for name, prompt in PROMPTS.items():
        t = time.time()
        try:
            p = generate_image(prompt, out / f"{name}.jpg")
            print(f"OK    {name}  {time.time() - t:.1f}s  -> {p}")
        except Exception as e:
            print(f"FAIL  {name}  {e}")
 