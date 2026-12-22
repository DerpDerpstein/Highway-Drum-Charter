"""Download the AI models once, so the first song doesn't wait for them."""
import torch

print("PyTorch", torch.__version__)
if torch.cuda.is_available():
    print("GPU:", torch.cuda.get_device_name(0))
else:
    print("WARNING: no CUDA GPU found. The AI will run on the CPU and be slow.")

print("Downloading Demucs (drum separation)...")
from demucs.pretrained import get_model
get_model("htdemucs_ft")
print("Downloading Beat This! (beat tracking)...")
from beat_this.inference import Audio2Beats
Audio2Beats(checkpoint_path="final0", device="cpu")
print("Checking ADTOF (drum transcription)...")
from adtof_pytorch import get_default_weights_path
import os
assert os.path.exists(get_default_weights_path()), "ADTOF weights missing"
import imageio_ffmpeg
print("ffmpeg:", imageio_ffmpeg.get_ffmpeg_exe())
print("All models ready.")
