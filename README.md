# Blocks4Mic

**Blocks programming for Smart Microscopy**, hosted by Fiji. Build experiments
with Blockly, acquire images through Micro-Manager, analyze them with Python or
Fiji macros, and use results to guide the next acquisition. Fiji launches the
interface and executes Fiji blocks in its own JVM.

![Blocks4Mic interface](docs/blocks4mic-interface.png)

## Install and launch

Use a recent Fiji installation with Java Appose **0.12.0** and its dependencies.
Build with a JDK 11+ and Maven:

```sh
mvn verify
```

Copy only `target/Blocks4Mic_Appose.jar` to Fiji's `plugins/` directory. Restart
Fiji, then choose **Plugins → Blocks4Mic → Blocks4Mic**. No adjacent
Python folder or existing Python installation is required.

On first launch, Blocks4Mic creates the Python 3.12 environment
`blocks4mic-fiji-20261123-jar1` and installs the dependencies declared in the JAR.
First launch needs network access. Startup and environment messages go to standard
output, visible when Fiji is launched from a terminal; download progress also
appears in Fiji's status bar.
Subsequent launches reuse the environment. The application and offline Blockly
assets are extracted to the user cache, outside `plugins/`.

A new workspace starts in simulated-camera mode; saved workflows restore their
selected source. For hardware, start Micro-Manager with
your microscope configuration and enable its pycro-manager server. Nothing moves
or acquires automatically at startup. Closing Blocks4Mic leaves Fiji and
Micro-Manager open.

If launching Micro-Manager fails, Blocks4Mic opens a file chooser for its launch
script and retries the selected file. Once the pycro-manager/ZMQ bridge responds,
the working path is saved in ImageJ preferences and reused on the next launch.
Cancelling the chooser or a failed retry does not replace the saved path. If
Micro-Manager is still running but its bridge is unavailable, enable the bridge
in that instance rather than launching a duplicate.

## Controls and workflow files

- **Run experiment** executes the connected blocks using the selected camera source.
- **Stop** inside Blocks4Mic requests cancellation of the experiment, while keeping
  the application open. Live acquisition has its own stop control.
- **Plugins → Blocks4Mic → Stop Blocks4Mic** closes the Blocks4Mic window and
  requests cancellation of its experiment, live acquisition, and Fiji processing,
  then shuts down its Python worker. Fiji and Micro-Manager stay open. Launch
  Blocks4Mic again from the plugin menu when needed.

Hardware actions already in progress may need to finish before cancellation takes
effect. Errors and cancellation attempt to restore loop-owned stage/channel settings.
Successful loops leave their final XYZ and channel settings active, so starting
live does not silently return to the beginning of an acquisition.

Save workflows as JSON and reopen them from the interface. Workflows, the
positions table, and camera source are stored independently of the microscope's
hardware configuration. Runtime files and images default to
`~/.blocks4mic-fiji-appose`; set `BLOCKS4MIC_DATA_DIR` to use another workspace.
The last workflow is restored on launch; experiments do not start automatically.

## Camera acquisition and multidimensional images

The **Camera** category provides:

| Block | Behavior |
| --- | --- |
| **acquire image · exposure … ms** | Sets the camera exposure, acquires one image, and makes it the current image. |
| **acquire image · current exposure** | Acquires using the camera's current exposure without changing it. |
| **nD builder · append C / Z / T** | Appends the current frame or stack along the selected dimension and passes the accumulated image forward. |

Both acquisition blocks wait for configured XY and focus stages before exposure.
A Micro-Manager device timeout prevents acquisition. Each has a **save TIFF**
checkbox; saving captures the original acquisition and its metadata. Image
processing and nD building do not automatically rewrite that TIFF. Live
acquisition pauses during image navigation until the final target is reached.
The live exposure control follows the displayed acquisition's exposure.

### nD builder

Arrays use **XYCZT** order: `(width, height, channels, z_planes, time_points)`,
including singleton dimensions. Camera YX/YXC frames are converted to this order
without changing their pixel values or dtype. For example:

```text
Loop over channels
  Acquire image · current exposure
  nD builder · append C
Show in Fiji ← current image
```

This produces `(X, Y, C, 1, 1)`. Separate builder instances on the same axis at
the same loop level also share an accumulator:

```text
Change channel → FITC
Acquire image
nD builder · append C
Change channel → Rhodamine
Acquire image
nD builder · append C
Show in Fiji ← current image
```

For C/Z/T stacks, put the C builder inside the channel loop, a Z builder after
that loop inside the Z loop, and a T builder after the Z loop inside the time
loop. All accumulators reset at the start of a run. Inner builders restart for
outer-loop iterations and when consumed by a different-axis builder. Incoming
images must match in dtype and every dimension other than the append axis.

A following Python block receives the complete five-dimensional array as `image`.
`image[:, :, c, z, t]` selects an XY plane; use `.T` for conventional YX array
operations. **show in Fiji** and Fiji processing receive a C/Z/T hyperstack.
The Matplotlib preview shows a maximum-intensity projection over C/Z/T with
`viridis`, automatic contrast, tight layout, and Y increasing downwards.

See the [nD builder guide](docs/USER_GUIDE.md#building-multidimensional-images)
for more on nesting and image references.

## Shared block store

Click the bright-orange **Store** category in the toolbox (or activate it with
Enter/Space) to browse [mutterer/blocks4mic-store](https://github.com/mutterer/blocks4mic-store).
Choose a category or search by title, author, or description, review the code,
then select **Add to workspace**. A security confirmation explains that blocks
contain arbitrary, unsandboxed code which can access files, the network, and
connected hardware when run. **Cancel** leaves the canvas unchanged; **Add block**
confirms the import. The block is attached after the selected block
when its next connection is free, or appended to the experiment when nothing is
selected. Imported blocks stay editable. Adding a block does not execute it.

The initial store includes **Find Maxima (Fiji)** and **Object detection (Python)**.
Each JSON entry contains a single serialized block with a stable ID, title,
author, description, and version. Repository folders define categories; adding
more entries does not require updating a catalogue. The store README documents
the format for contributors.

Browsing requires an internet connection and uses GitHub's public API. The dialog
reports network errors and offers **Refresh**. Each load uses a single repository
revision; invalid entries are skipped with an explanation. Imported code and
source metadata are saved in the workflow, so running saved workflows does not
require network access and later store updates do not silently replace code.

## Processing inputs and outputs

Processing follows the connected workflow, for example:

```text
Acquire image → Python processing → Fiji processing → use result keys
```

There are two separate data streams: the **current image** and the **latest
processing result**. Acquisition replaces the current image. Each successful
processing block replaces the result; results are not automatically merged.
Starting a new run resets both. Acquisition alone does not clear an earlier
processing result from the same run.

| Mechanism | Python block | Fiji block |
| --- | --- | --- |
| Image input | `image`: current 2D intensity or 5D XYCZT array; `rgb_image`: original RGB array when available | Current image already selected as a hidden ImageJ batch image |
| Previous result input | `inputs`: latest Python **or Fiji** result, or `None` before the first result | Not currently passed to the macro; there is no automatic `inputs` variable |
| Metadata input | `metadata` dictionary | JSON in the image's Info property: `getMetadata("info")` |
| Structured output | Assign a JSON-compatible dictionary to singular `result` | Assign a JSON dictionary **string** to plural, lowercase `results` |
| Image output | Assign to `image` to update the current image and preview | Image edits stay inside Fiji; they are not returned to the Python image cache |

### Python block

Acquire an image first when your code needs pixels. The script has these names:

| Name | Contents |
| --- | --- |
| `image` | Current NumPy image, or `None` if no image has been acquired. RGB input becomes the maximum channel value per pixel, yielding 2D intensity. nD builder output stays a full XYCZT array. |
| `rgb_image` | Original `(height, width, 3)` RGB array, or `None` for grayscale input. |
| `inputs` | A copy of the latest processing result. Use `inputs or {}` when there may be no preceding result. |
| `metadata` | Current image metadata, including available acquisition and calibration information. |
| `payload` | Current image reference and associated fields, such as `image_id` and metadata; this is not the pixel array. |
| `np`, `ndimage`, `tifffile` | NumPy, `scipy.ndimage`, and tifffile, already imported. |
| `params` | Processing parameters, including timeout and previous-result `inputs`. |

For example, calculate a measurement and forward a value from the previous block:

```python
if image is None:
    raise ValueError("Acquire an image before this block")

previous = inputs or {}
mean_intensity = float(image.mean())
result = {
    "mean_intensity": mean_intensity,
    "found": bool(mean_intensity > 100),
    "previous_count": int(previous.get("number_of_objects", 0)),
}

# Optional image output: display and pass this mask to later processing blocks.
image = image > mean_intensity
```

Assign outputs to `result`; a top-level `return` is not the output mechanism.
Use native JSON values: dictionaries, lists, strings, booleans, finite numbers,
and `None`. Convert NumPy values with `float()`, `int()`, `bool()`, or `.tolist()`.
Keep arrays in `image`, rather than putting a NumPy array directly in `result`.

The final non-`None` `image` is returned even if you leave it unchanged. It must be
a nonempty numeric 2D image, an RGB array with three channels, or a 5D XYCZT array. Set
`image = rgb_image` to preserve RGB output after processing color input. Set
`image = None` for result-only processing that keeps the preceding current image.
Metadata edits accompany a returned image; metadata must remain a dictionary.
Updating the current image does not rewrite an already-saved acquisition TIFF.

Each execution runs in a fresh, time-limited Python subprocess. Local variables
and imports do not persist between blocks: explicitly include values in `result`
and read them as `inputs` in a later Python block. Workflow globals are not
automatically injected into the script. The subprocess receives a NumPy image
snapshot and JSON inputs; temporary handoff files are cleaned up afterward.
`print()` is diagnostic output, not a substitute for `result`.
Python processing uses a fixed internal 60-second timeout.

### Fiji block

The current image is transferred through shared memory into an ImageJ-owned copy
and selected for **hidden batch processing**. No `open()` call, file path, or saved
TIFF is required. Acquisition saving remains independent. Metadata can be read as
a JSON string with `getMetadata("info")`; it is not automatically parsed into
macro variables. Previous results and workflow globals are not currently passed
as macro variables.

For example, measure the current image:

```ijm
getStatistics(area, mean, minimum, maximum, deviation);
found = "false";
if (mean > 100) found = "true";

results = "{\"mean_intensity\":" + d2s(mean, 6)
    + ",\"found\":" + found + "}";
```

`results` must contain a valid JSON **object**, not a bare array or ordinary text.
The host reads this variable directly; neither `print("results=...")` nor the
Fiji Log window is used as the output channel. The host handles returning the
value, so no explicit `return` is required. Custom keys are preserved as written.

The bundled Find Maxima macro builds a result like this:

```json
{
  "positions": [
    {
      "x": 12,
      "y": 8
    },
    {
      "x": 30,
      "y": 20
    }
  ],
  "number_of_objects": 2,
  "coordinate_system": "image_pixels"
}
```

It detects bright objects on a dark background. For a literal example, the same
structure is assigned in ImageJ macro syntax using escaped quotes:

```ijm
results = "{\"positions\":[{\"x\":12,\"y\":8}],\"number_of_objects\":1,\"coordinate_system\":\"image_pixels\"}";
```

Fiji-side edits do not change Blocks4Mic's cached pixels or preview. The input
copy is released after processing, and its modified pixels are not returned as
an image output. Use a Python image output when later blocks need modified
pixels. Fiji macros execute serially in the host; timeout and Stop request
cancellation, which may wait for an uninterruptible plugin call to finish.
Fiji processing uses a fixed internal 60-second timeout.

### Read results and use positions

**Outputs** shows the complete latest result. The **get result key** block
works after either a Python block or a Fiji block. Enter a literal key such as
`number_of_objects`, `found`, or `mean_intensity` to use that value in conditions, alerts, or global assignments.
Missing keys report an error. To retain an earlier value, save it in a workflow
global before the next processing block replaces the result.

The getter supports numbers, strings, booleans, supported lists, and stage
positions. Arbitrary nested dictionaries and `null` may be retained in Outputs
and Python `inputs`, but are not general Blockly value types. Dotted key paths
such as `summary.count` are not traversed automatically.

The key `positions` has special handling: it returns validated XYZ stage
positions. For detected image coordinates, return `coordinate_system:
"image_pixels"` and configure **Pixel Size Calibration and its affine transform in Micro-Manager** before reading the
positions key. Coordinates must refer to the original acquired frame. They are
converted using that frame's acquisition position and calibration. For positions
already expressed in micrometers, return `coordinate_system: "stage_um"` and
include numeric `x`, `y`, and `z` for every position. Up to 10,000 positions are
supported. For an nD stack, return explicit XYZ stage positions tagged
`stage_um`: automatic pixel-to-stage conversion requires a single acquired
frame. Reading a result or adding positions to the table does not itself
move the microscope; a move block or position loop performs movement.

### Objective changes and field of view

Micro-Manager is the source of physical pixel calibration. Configure its Pixel
Size Calibration for each objective and its affine transform for camera/stage
orientation. Each acquired frame captures those values. Objective changes update
the next frame’s field of view; existing images and detections retain their
original calibration. Acquire a new image or use live view to see the new scale.

The captured stage XY stays at the center when the field of view changes.
With valid pixel size alone, the preview shows distances in µm relative to the
image center, with zero centered.
Pixel-based movement and position conversion require a valid affine calibration;
missing or inconsistent data disable those actions. The old calibration block is
removed automatically from saved workflows when loaded, preserving the rest of
the connected sequence. See the [calibration guide](docs/USER_GUIDE.md#pixel-size-and-stage-coordinates).

### Display an image explicitly

Use **Image processing → show in Fiji**, connected to **current image**, to open
an image window. It can display the latest acquisition or Python image output.
You can instead connect an image global to display an earlier frame, provided
its reference is still in the 32-image cache. Display does not replace the
latest processing result. Custom macros can explicitly open windows, but the
default Fiji processing path stays hidden.

See the [user guide](docs/USER_GUIDE.md),
[TIFF metadata](docs/TIFF_METADATA.md), and [project abstract](docs/abstract.md).

## Development

```sh
mvn verify
mvn dependency:tree
python -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
QT_QPA_PLATFORM=offscreen python -m pytest -q
```

The Maven build uses the SciJava parent, explicit dependencies, and no local Fiji
classpath or shaded platform JARs. It packages the Python app, environment
specification, offline assets, and patched Appose worker into one plugin JAR.
Building does not deploy the plugin or publish anything.

Real Fiji/Appose integration tests are opt-in:

```sh
python tools/integration_test.py --fiji /path/to/Fiji
python tools/integration_test.py --fiji /path/to/Fiji --gui
```

See [development](docs/DEVELOPMENT.md) for layout, dependency policy, environment
management, test coverage, and explicit local deployment.

## License

[BSD-2-Clause](LICENSE). Bundled Blockly and Appose retain their upstream
licenses; see [third-party notices](THIRD_PARTY_NOTICES.md).
