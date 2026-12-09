# Blocks4Mic 0.2

A Fiji plugin with an Appose-hosted Python/Qt interface, a locally bundled **Blockly** editor, and a live camera panel. It connects to the camera, stages, and configuration presets in your local Micro-Manager through pycro-manager.

## Launch from Fiji

Install the single plugin JAR and use **Plugins → Blocks4Mic → Blocks4Mic**. Appose creates the Python runtime on first launch. See the [installation guide](../README.md) for requirements and environment details.

## Blocks

| Block | Behavior |
| --- | --- |
| Working directory | Choose a local folder with the folder-icon button, then execute this block before acquisition (usually under vars) to save captured TIFFs there. Empty or absent uses the default image folder. Saved with the workflow; resets each run. |
| Vars | Optional head block. Its attached blocks run before the experiment on every run. |
| Number operators | Add, subtract, multiply, divide, remainder and power. Inputs must be numbers; results must be finite real numbers. |
| Boolean operators | AND, OR, XOR and NOT. Inputs must be booleans. AND and OR skip the right input when the left already determines the result. Available with arithmetic and comparisons in Operators. |
| Current time | Return Unix time in seconds since January 1, 1970 UTC, including fractional seconds. Evaluated fresh during execution; connect to comparisons or store in a number global. This is wall-clock time and may change with system clock adjustments. |
| Add to positions table | Append a position or position list to the visible table. Check Clear first to replace it; an empty list with Clear first empties the table. No stage movement. |
| Read positions table | Return a copy of the current table as a position list. Available with Add to positions table in Positions table. |
| Position / coordinate | Build an XYZ position in stage micrometers from number values, or read its X, Y or Z coordinate. |
| List / append | Create a list with 0–100 connected values (change the item count), or append a value to an initialized global list. Lists may contain positions and nested lists; the runtime limit is 10,000 items per list. |
| For each global in list | Iterate over a snapshot of a list, assigning each item to the named global before running the body. Empty lists skip the body. The item global retains its last value and follows the usual fixed-type rule, so use items of the same type. |
| Current position | Read the current XYZ stage coordinates in micrometers as a position value. Available in Stage; connect to a global, coordinate getter, or Add to positions table. Read fresh on every evaluation. |
| Move to position | Move the stages to an absolute XYZ position value in micrometers. |
| Set / get global | Assign or read a named global variable shared across all loops and branches. Plug number, text, boolean, position, list, or get blocks into value inputs. |
| If / then / else | Evaluate a boolean or a comparison and execute the matching branch. Comparisons support =, ≠, <, ≤, >, ≥. |
| Loop forever | Repeat the body until a Stop experiment block or the Stop button stops the run. The finite-run action limit is disabled inside this loop. |
| Alert | Show a value followed by inline text as a non-blocking notification. Set the delay before fading (seconds, default 1) and background color using the color picker. Fade takes 0.3 seconds. The value input is optional for text-only alerts. Execution continues immediately. Available in Conditions. |
| Stop experiment | Stop the entire experiment from any nesting level, reporting Stopped and restoring loop-owned stage/channel settings. Put it inside an If branch to stop conditionally. |
| nD builder | Append the current image along C, Z, or T and pass the accumulated image to the following blocks. Stored as a NumPy array in XYCZT order, including singleton dimensions. Available in Camera. |
| Acquire image — current exposure | Acquire without setting exposure, using the camera’s current value. Waits for XY/focus stages, updates the current image, and optionally saves TIFF with the actual exposure in metadata. Available in Camera. |
| Loop over time | Repeat nested blocks for N points at the specified interval in seconds. Slow operations can lengthen intervals. |
| Loop over Z | Visit N focus planes with a start, step in µm, and relative/absolute mode. Relative starts are offsets from Z when entering this loop. Place Acquire inside to collect a stack. Successful stacks leave Z at the final plane; errors or cancellation restore starting Z. |
| Device property | Choose a loaded Micro-Manager device and one of its editable properties, then type a value (initially blank). Property choices change with the device. Available in Devices, with a Refresh devices button. Changes wait for the device to settle. |
| Change channel / objective | Apply the selected Micro-Manager preset and wait for it to settle before the next block. Available in Microscopy loops. Read MM presets to populate choices. Explicit changes remain active afterwards (a successful enclosing channel loop leaves its final channel active). |
| Loop over channels | Choose a configuration group; visit all its presets in Micro-Manager's order, waiting for each configuration to settle. Read actual groups/presets from MM; the app does not assume hardware channel names. The final preset stays active after success; errors or cancellation restore the original preset. |
| Loop over positions | Visit the editable XYZ table, or the latest Python result's stage positions. The final XYZ stays active after success; errors or cancellation restore the original XYZ. |
| Move XYZ relative | Add offsets in µm to the current stage position and wait for movement to finish. |
| Move XYZ absolute | Move to explicit XYZ coordinates in µm and wait. |
| Acquire image | Snap the selected camera with the specified exposure in ms, refresh the live panel, and optionally save a TIFF. |
| Get result key | Read a named key from the latest Python or Fiji result dictionary, such as positions, number_of_objects or found. Supports numbers, strings, booleans, lists and stage XYZ positions. Missing keys report an error. Available in Image processing. |
| Python image processing | Run editable Python on the latest image; return an image, position lists, object counts, or arbitrary JSON values. |

Nest loops in whichever order your experiment needs. Connected blocks run sequentially. One **experiment** root defines the workflow, with an optional **vars** root for initialization; disconnected enabled blocks must be connected or removed before running. Add the vars head from the Variables toolbox category. Globals reset each run, must be set before being read, and retain their initial type during the run. Comparisons require matching types; booleans, positions, and lists support equality and inequality. List and position assignments copy their values. Iterating a position list does not move the stage automatically: place **Move to position** in the loop body and connect **get global item** to it. Explicit moves leave the stage at the last target. The highlighted block and footer show execution progress.

Each saved image is a separate TIFF named with available zero-padded position/channel/Z/time indices followed by a UTC timestamp (for example `p000_c001_z002_t003_<timestamp>.tif`; unindexed frames use `img_<timestamp>.tif`) with JSON metadata in ImageDescription and an identical ImageJ Info copy, readable using Fiji `getMetadata("info")`. It contains time/channel/Z/position indices, actual stage coordinates, readable device properties and presets, original camera tags, exposure, the workflow definition and variable values, and a run ID. See [TIFF metadata](TIFF_METADATA.md). Files persist under `~/.blocks4mic-fiji-appose/images` unless a working directory block selects another folder. Z stacks are sets of labelled plane TIFFs; this version does not assemble a multidimensional OME-TIFF or use hardware-triggered sequencing.

Use **Run experiment** to execute a snapshot of the connected blocks. **Stop** cancels between hardware actions and interrupts an active Python worker. Successful loops retain their final Z/XYZ/channel settings so starting live does not silently change the field. Errors or cancellation restore loop-owned settings when the hardware permits. A camera exposure or device move already in progress cannot be interrupted. Explicit Move blocks outside loops leave the stage at the requested target.

Live preview and experiments share one hardware reservation. Stop live view before running an experiment. The camera side panel continues to display images acquired or processed by the experiment. Display contrast/downsampling does not alter saved image pixels. The image is embedded in a Matplotlib graph using viridis, tight layout, and a hidden toolbar. RGB previews show maximum-channel intensity. With a valid Micro-Manager pixel size and affine calibration, axes show stage X/Y in micrometers, centered on the acquisition position. Rotations and flips follow Micro-Manager’s affine transform. With pixel size alone, axes show relative image distances in micrometers and pixel-based movement is disabled. With no valid pixel size, axes show pixels. Images retain their acquisition position and calibration; later stage moves or calibration changes do not change object coordinates from earlier frames.

## Python object detection and outputs

The Python block contains a ready-to-edit object-detection sample. Click its inline label to give each block a descriptive name; labels are saved with the project. Click its **pencil**, or right-click and select **Edit Python**. Place an Acquire block before it.

The sample smooths the image, subtracts background, thresholds foreground, removes components smaller than eight pixels, and computes intensity-weighted centroids. It previews the detected-object mask and returns:

```json
{
  "positions": [
    {"x": 123.4, "y": 56.7, "unit": "px", "area_px": 42}
  ],
  "number_of_objects": 1,
  "coordinate_system": "image_pixels"
}
```

Click **Outputs** to inspect the latest result or save it as JSON. Counts also appear in the progress footer. The sample is a starting point: tune smoothing, thresholding, and minimum area for your images.

Available Python variables:

| Variable | Meaning |
| --- | --- |
| `image` | Most recently acquired/processed NumPy image, or `None` before acquisition. Assign a numeric 2D, RGB, or 5D XYCZT array to update the current image. nD builder input remains five-dimensional in Python. |
| `result` | Assign JSON-serializable results: dictionaries, numbers, strings, lists, etc. |
| `inputs` | Result returned by the preceding Python block, including position lists or values. |
| `metadata`, `payload` | Metadata and image reference from the preceding acquisition/processing block. |
| `np`, `ndimage`, `tifffile` | Pre-imported NumPy, SciPy ndimage, and TIFF helpers. |
| `params` | Worker parameters, including timeout and previous outputs. |

Other installed modules can be imported normally. Each block runs in a separate process with a fixed internal 60-second timeout. Scripts have your account permissions; they are trusted code, not sandboxed code. Exceptions appear in the status footer. Image changes do not modify the original acquired image or an already saved TIFF. Acquire's save checkbox saves acquisition data; the Python sample changes only the displayed image. Use `tifffile.imwrite` in your own processing code to save processed outputs.

### Feed Python positions to a positions loop

Pixel coordinates are not stage coordinates. Convert detected pixels with your microscope's calibrated pixel-to-stage transform, including camera orientation, then output absolute XYZ in micrometers:

```python
result = {
    "positions": [
        {"name": "Object 1", "x": 100.0, "y": 200.0, "z": 5.0},
        {"name": "Object 2", "x": 120.0, "y": 210.0, "z": 5.0},
    ],
    "coordinate_system": "stage_um",
    "number_of_objects": 2,
}
```

Set a subsequent positions loop to **from Python output**. Every position must have finite `x`, `y`, and `z`. An individual `unit: "um"` or `"µm"` also explicitly marks a position as a stage coordinate. Pixel outputs from the default sample are rejected for stage movement. An empty stage-position list skips the loop.

A later Python block can compute further values:

```python
result = {"double_count": inputs["number_of_objects"] * 2}
```

Outputs are available for the current run; export JSON to retain them. The in-memory image cache holds 32 frames; saved acquisition TIFFs persist.

## Projects and Fiji processing

The workflow and positions autosave under `~/.blocks4mic-fiji-appose`. **Save as…** and **Open** exchange complete JSON projects. Use `BLOCKS4MIC_DATA_DIR` for a separate workspace/output location.

Python processing runs on the current image in a separate worker. Fiji processing transfers it in shared memory and runs invisibly in the host Fiji interpreter. Assign a JSON dictionary string to `results` in a Fiji macro; no `open()` call is needed. Both processing blocks share the existing result getters and **Outputs** view. The [processing inputs and outputs reference](../README.md#processing-inputs-and-outputs) documents script variables, previous-result inputs, image outputs, JSON examples, and result getter behavior for both block types.

Use **show in Fiji**, connected to **current image** or an image global, for explicit display. Processing inputs stay hidden. Image globals retain cache references; they do not preserve frames beyond the 32-image cache limit. See the [README](../README.md) for the macro contract and [development guide](DEVELOPMENT.md) for building and testing.

## Iterate detected positions using a global list

Connect these blocks under **experiment**:

```text
acquire image
Python image processing
set global targets to [get result key "positions"]
for each global target in list [get global targets]
  move to position [get global target]
  acquire image
```

The processing block must return `result = {"coordinate_system": "stage_um", "positions": [{"x": 100, "y": 200, "z": 5}]}` (or tag each position with `unit: "um"`). An empty positions list skips the loop. The whole list is validated before it is returned; reading it before Python has produced positions reports an error. A global list stores a copy, so later processing results do not replace its targets.

The detection sample outputs image pixels. Convert those pixels to stage micrometers with your calibrated pixel-to-stage mapping in the Python block; changing the coordinate tag alone does not perform that conversion. Generic For each loops require an explicit Move to position block and leave the stage at the last target.

Use **get result key "number_of_objects"** directly in a comparison, or **get result key "positions"** as the list input of For each. Keys are literal dictionary keys (no dotted paths). Position outputs retain the stage-coordinate checks. Existing saved Positions from Python output blocks still load.

Table blocks start with the current editor table when Run is clicked. Writes update the visible table and autosave it; later reads and Loop over positions (from positions list) use the updated rows. Inputs are validated before changing the table. A saved global list remains a copy.

## Pixel size and stage coordinates

Configure **Pixel Size Calibration** in Micro-Manager for every objective and other magnification-changing device. Configure its **Affine Transform** as well to relate camera pixels to XY stage movement, including rotations and flips. Micro-Manager already accounts for camera binning and known magnification devices; Blocks4Mic does not apply those corrections a second time.

Each acquired image captures the current Micro-Manager pixel size, affine transform, stage coordinates, and field of view. Changing objectives updates the scale of the next acquired frame; an already-displayed image retains its own captured scale. Start live view or acquire a new image to see the new field of view. Stage coordinates themselves remain in micrometers.

The preview, detected-position conversion, click-to-move, saved TIFF metadata, and explicit Fiji display use the image’s captured calibration. An objective change or later movement does not reinterpret detections from an older frame. Pixel positions must refer to the original acquired frame, without unaccounted cropping or resizing.

```text
stage X = acquisition X + XX × (column − image center column) + XY × (row − image center row)
stage Y = acquisition Y + YX × (column − image center column) + YY × (row − image center row)
stage Z = acquisition Z
```

The linear coefficients come from Micro-Manager’s affine transform, and the zero-based image center is `((width-1)/2, (height-1)/2)`. Its fixed translation is replaced by the acquisition position. Missing, singular, non-finite, or scale-inconsistent affine data disable pixel-based navigation and position conversion. A valid scalar pixel size still permits field-of-view display in micrometers, without assuming a stage orientation. In that case, preview axes show offsets from the image center, so changing objectives keeps zero centered; these offsets are not stage coordinates.

The old calibration block has been removed. Loading an older workflow removes that block and preserves its following blocks, with a notification to configure Micro-Manager instead. Its former manual coefficients are not applied. The simulator uses an explicitly synthetic 1 µm/pixel scale.

With Micro-Manager calibrated, the detection sample can be used directly:

```text
experiment
  acquire image
  Python image processing (or Fiji processing)
  add to positions table [get result key "positions"] [clear first ✓]
  loop over positions [from positions list]
    acquire image
```

Reading `positions` converts outputs tagged `coordinate_system: image_pixels` (or individual `unit: px`) into validated stage positions. Outputs already tagged `stage_um` are used as supplied. No calibration is guessed from objective names or a fixed default pixel size.

The bottom **Channel & Objective** panel shows preset buttons for those two groups (including the configured Micro-Manager channel group). Clicking a button applies the preset, waits for it to settle, and highlights the reported active preset. Use Read MM presets to refresh after external changes. Buttons are disabled while an experiment runs. Channel loops run all presets in their selected group; panel buttons control the current setting.

## Micro-Manager connection and launcher

The experiment bar shows the selected camera source separately from the Micro-Manager connection. **Micro-Manager online** means the local pycro-manager/ZMQ bridge on port 4827 answered a connection handshake; it does not mean that live camera acquisition is running. Status refreshes every three seconds without blocking the editor.

Click **Micro-Manager offline · launch** to run `../micromanager/launch-mm.sh`, resolved relative to this checkout. The status changes to Starting while the application opens. Complete the Micro-Manager startup/configuration prompts and enable the pycro-manager/ZMQ server if needed. If the launched process remains open without a bridge, the bar reports **bridge unavailable**; it does not start another copy. Launcher errors are reported in the editor. Launching Micro-Manager does not change the selected camera source, and closing Blocks4Mic leaves Micro-Manager running.

## Pattern position lists

In **Positions table**, **generate position list** returns absolute XYZ stage positions without moving. Choose **raster**, **snake**, **random**, or **spiral**, following the scan orders in [enderscopy](https://github.com/mutterer/enderscopy/blob/main/enderscope/scan_patterns.py). Connect it to **add to positions table**, **set global**, or **for each** (with a Move to position inside).

The origin input accepts a position; left unconnected, it reads the current stage XYZ when evaluated. X/Y spacing scales pattern coordinates in µm; Z remains the origin Z. Raster and snake use columns and rows, starting at the origin; snake reverses alternate rows. The square spiral starts at the origin and steps +X, +Y, −X, −Y. Random uses point count and seed, reproducing the reference's uniform 0–180 range on each axis, multiplied by spacing and offset by origin. Negative spacing reverses an axis. Random and spiral use point count; grid patterns use columns × rows. Lists are limited to 10,000 positions. Store a generated list in a global variable to reuse the same origin after moving.

To visit a list stored in a global variable, choose **from variable** in **loop over positions** and connect **get global** to its **variable list** slot. The loop validates and snapshots the XYZ list before moving, then leaves the stage at the final position after success (restoring the original position on errors or cancellation). An empty list skips the loop.

## DemoCamera RGB frames

The objective/channel-aware DemoCamera may return BGRx byte or short buffers for RGB32/RGB64. Blocks4Mic decodes these to RGB arrays (uint8/uint16), retaining color for TIFF saving. Grayscale 8-/16-bit frames retain their original values. Existing Python blocks receive a 2D image containing the maximum RGB component at each pixel, so the default detector continues working with DAPI/FITC/Rhodamine/Cy5 pseudocolors. The original color array is also available as `rgb_image`; assign `image = rgb_image` to output it from a Python block.

After replacing the adapter, restart Micro-Manager and enable its pycro-manager/ZMQ server on port 4827. Blocks4Mic must show **Micro-Manager online** and use the Micro-Manager camera source to acquire from the adapter.

Device lists refresh when the editor opens, when the camera source changes, or when Micro-Manager connects; use **Devices → Refresh devices** after loading additional devices. Only properties writable after initialization are listed. Saved projects retain dropdown choices. Runtime preflight checks that the device/property still exists, is writable, and accepts the entered value before executing hardware actions.

The camera dock is capped at one-third of the window width and scrolls its controls if needed. The blocks library uses compact labels. Opening a workflow automatically zooms and centers the canvas to fit all its blocks, including widely separated stacks.

The top bar includes **New workflow**, which starts with an empty experiment and positions table while retaining the camera source and loaded catalogs, and **Images**, which opens the configured working directory in the system file browser (defaulting to the usual images folder). During a run Images uses the active capture directory. New workflow asks before replacing existing content and is unavailable during acquisition.

Double-click a calibrated point in the image plot with the left mouse button to center it using a smooth eased XY move. The target comes from the displayed frame’s calibrated stage axes, including rotations and flips; Z stays unchanged. Preview frames update during idle navigation and live view can continue. No TIFFs are saved by navigation. Navigation is disabled during experiments, when a move is already active. Stop cancels remaining steps.

Camera acquisition waits for the configured XY and focus stages to finish moving, using Micro-Manager’s device timeout. A timeout prevents exposure. During preview navigation, live acquisition pauses until the final target is reached; intermediate easing positions are not acquired.

### Building multidimensional images

Place **nD builder → C** directly after Acquire inside a channel loop. Each pass appends the current frame to the same builder, producing `(width, height, channels, 1, 1)`. It preserves pixel values and dtype. Following Python blocks receive the complete five-dimensional array as `image`; `image[:, :, c, z, t]` is an XY plane. Camera inputs are converted from YX or YXC into XYCZT, so conventional YX display of a plane uses `.T`.

For nested stacks, put a C builder after Acquire inside the channel loop, a Z builder after the channel loop inside the Z loop, and a T builder after the Z loop inside the time loop. The selected array axis is independent of the enclosing loop type. Inner builders restart for each outer iteration; all builders reset when a run starts. Builder blocks with the same selected axis at the same loop nesting level share an accumulator. For example, Acquire → C builder → Acquire → C builder produces a two-channel image even with two distinct builder blocks. Inputs must match in dtype and every dimension other than the selected append axis. An incoming stack appends its entire extent along that axis. When a different-axis builder consumes an inner stack, the inner accumulator restarts for the next stack.

The builder replaces the current image reference with the accumulated array. Save it in a global with **current image** if needed, or connect **current image** to **show in Fiji** after the loop to display a C/Z/T hyperstack. Fiji processing also receives the hyperstack. The preview shows a maximum-intensity projection over C/Z/T. A subsequent camera acquisition replaces the current image with a new frame while the builder retains its accumulator. Builder output alone does not save a TIFF. Python/Fiji result dictionaries remain separate from image data. Pixel-position conversion from a stack is unavailable because it has no single acquisition plane.

### Store

Click the bright-orange **Store** category in the toolbox, or press Enter/Space on it, to open the shared block browser. Returning focus to the category does not reopen a closed dialog. Categories come from folders in [blocks4mic-store](https://github.com/mutterer/blocks4mic-store). Filter by category or search titles, authors, and descriptions. Select a block to see its author, version, description, and code; **Add to workspace** opens a security confirmation before import: blocks contain arbitrary unsandboxed code which can access files, the network, and connected hardware when executed. **Add block** confirms; **Cancel** leaves the canvas unchanged. Import does not execute the block. When no workspace block is selected it appends to the experiment. Store code and provenance remain in the saved workflow. Browsing/refreshing requires network access; running an imported block does not fetch it again. The initial entries are Fiji Find Maxima and Python object detection. Use an acquisition block before either example.
