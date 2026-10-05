"""Build a repeatable test clip from one still photo of a person.

The person is segmented (MediaPipe selfie segmenter), the background is
inpainted, and the person is composited back moving along a scripted path:
    0-2 s still | 2-5 s gentle sway | 5-8 s violent motion | 8-12 s still
which exercises reconstruction -> fragmentation -> explosion -> reassembly.

    python tools/make_test_clip.py STILL.jpg OUT.mp4
"""
import math
import os
import sys

import cv2
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def person_mask(img):
    import mediapipe as mp
    from mediapipe.tasks.python import BaseOptions
    from mediapipe.tasks.python import vision as v

    seg = v.ImageSegmenter.create_from_options(v.ImageSegmenterOptions(
        base_options=BaseOptions(model_asset_path=os.path.join(ROOT, "models", "selfie_segmenter.tflite")),
        output_confidence_masks=True))
    rgb = cv2.cvtColor(img, cv2.COLOR_BGR2RGB)
    res = seg.segment(mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb))
    m = res.confidence_masks[0].numpy_view().copy()
    return cv2.GaussianBlur(m.astype(np.float32), (7, 7), 0)


def path(t):
    if t < 2:
        return 0.0, 0.0
    if t < 5:
        return 45 * math.sin(2 * math.pi * 0.5 * (t - 2)), 10 * math.sin(2 * math.pi * 0.9 * (t - 2))
    if t < 8:
        k = min(1.0, (t - 5) / 0.3, (8 - t) / 0.3)
        return k * 230 * math.sin(2 * math.pi * 1.4 * (t - 5)), k * 70 * math.sin(2 * math.pi * 2.1 * (t - 5))
    return 0.0, 0.0


def main():
    still, out = sys.argv[1], sys.argv[2]
    img = cv2.imread(still)
    img = cv2.resize(img, (1280, 720))
    m = person_mask(img)
    hard = (m > 0.3).astype(np.uint8) * 255
    hard = cv2.dilate(hard, np.ones((15, 15), np.uint8))
    bg = cv2.inpaint(img, hard, 9, cv2.INPAINT_TELEA)
    fps, secs = 30, 12
    vw = cv2.VideoWriter(out, cv2.VideoWriter_fourcc(*"mp4v"), fps, (1280, 720))
    a = m[..., None]
    for i in range(fps * secs):
        dx, dy = path(i / fps)
        M = np.float32([[1, 0, dx], [0, 1, dy]])
        fg = cv2.warpAffine(img, M, (1280, 720), borderMode=cv2.BORDER_REPLICATE)
        am = cv2.warpAffine(a, M, (1280, 720))[..., None]
        frame = (fg * am + bg * (1 - am)).astype(np.uint8)
        noise = np.random.default_rng(i).normal(0, 1.5, frame.shape)
        vw.write(np.clip(frame + noise, 0, 255).astype(np.uint8))
    vw.release()
    print("wrote", out)


if __name__ == "__main__":
    main()
