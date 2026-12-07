"""Editable sample for the image-processing block."""
OBJECT_DETECTION = '''# Acquire an image before this block. All detected coordinates below are pixels.
# Available: image (2D intensity), rgb_image (original color, or None),
# np, ndimage, tifffile, metadata, payload, params, inputs.
if image is None:
    raise ValueError("Place an acquire block before Python image processing")

smooth = ndimage.gaussian_filter(image.astype(np.float32), 1.0)
background = ndimage.gaussian_filter(smooth, 15.0)
signal = np.maximum(smooth - background, 0)
threshold = float(signal.mean() + 3.0 * signal.std())
labels, _ = ndimage.label(signal > threshold)
areas = np.bincount(labels.ravel())
object_ids = np.flatnonzero(areas >= 8)
object_ids = object_ids[object_ids != 0]  # exclude background
centers = ndimage.center_of_mass(signal, labels, object_ids)

positions = [
    {"x": float(column), "y": float(row), "unit": "px",
     "area_px": int(areas[label])}
    for label, (row, column) in zip(object_ids, centers)
]
result = {
    "positions": positions,
    "number_of_objects": len(positions),
    "coordinate_system": "image_pixels",
}
# Show the detected-object mask in the live image panel.
image = np.isin(labels, object_ids)
print(f"Detected {len(positions)} objects")

# Configure Pixel Size Calibration and its affine transform in Micro-Manager, then get result key
# positions to convert these pixels automatically. Alternatively output stage coordinates:
# result = {"positions": [{"x": 100.0, "y": 200.0, "z": 5.0}],
#           "coordinate_system": "stage_um", "number_of_objects": 1}
'''
