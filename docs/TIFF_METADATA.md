# Blocks4Mic acquisition TIFFs and Fiji metadata

## Filenames

Images saved by Blocks4Mic use:

```text
p000_c001_z002_t003_YYYYMMDDTHHMMSS_ffffffZ.tif
p000_c001_z002_t003_20261117T093501_387665Z.tif
t012_20261117T093501_387665Z.tif
img_20261117T093501_387665Z.tif
```

Prefixes appear in **position (`p`), channel (`c`), slice/Z (`z`), time (`t`)** order. Only indices present in the acquisition context are included. Indices are zero-based and padded to at least three digits; values above 999 expand without truncation. For a frame with no applicable indices, the prefix remains `img_`. Frame counters and generic list indices do not substitute for these acquisition dimensions.

The timestamp stays at the end and is the file's save time in **UTC**, with six-digit microseconds. `Z` identifies UTC. Files are created exclusively so existing data are never overwritten. If a timestamp collides with an existing filename, the timestamp advances by one microsecond until an unused name is found. The actual acquisition timestamp is recorded separately inside the TIFF.

The working-directory block selects the folder as before. With no selected directory, the default remains `~/.blocks4mic-fiji-appose/images/`. The acquire block's Save TIFF checkbox still controls whether a file is written. This convention applies to application-managed saves; user Python code that calls `tifffile.imwrite` itself controls its own output.

## Where the metadata are stored

Every saved image contains a JSON document in **TIFF ImageDescription (tag 270)**. The identical JSON is also stored in the **ImageJ Info metadata** (private TIFF tags 50838/50839). The second copy makes it available to Fiji's standard Info macro function without relying on a TIFF importer's interpretation of arbitrary descriptions.

With a TIFF open in Fiji/ImageJ, run:

```javascript
info = getMetadata("info");
print(info);
```

`getMetadata("Info")` also works. The installed ImageJ macro interpreter has been used to verify both forms on grayscale, RGB8, and RGB16 TIFFs. See [ImageJ's macro reference](https://imagej.net/ij/developer/macro/functions.html#getMetadata). The returned value is JSON text, not a flattened key/value table; parse it with a JSON-capable downstream tool when retrieving individual nested fields.

An example macro is supplied as [read-acquisition-metadata.ijm](read-acquisition-metadata.ijm).

In Python:

```python
import json
import tifffile

with tifffile.TiffFile("img_20261117T093501_387665Z.tif") as tif:
    metadata = json.loads(tif.pages[0].description)
    stage = metadata["stage"]
    indices = metadata["indices"]
    print(stage["x_um"], stage["y_um"], stage["z_um"])
    print(indices["time_index"], indices["position_index"])
```

## Record structure

Workflow captures use schema `blocks4mic.acquisition.v1`. All loop indices are **zero-based**. Indices not applicable to a frame are `null`, rather than a fabricated zero. Channel preset order is distinct from channel-loop iteration order.

| JSON field | Meaning |
| --- | --- |
| `application`, `metadata_schema` | Application name and schema identifier. |
| `source` | Camera source, such as `Micro-Manager` or `simulation`. |
| `acquired_at_utc`, `timestamp_unix_s` | Acquisition start time in UTC ISO format and Unix seconds. Micro-Manager's own timing tags are also retained when supplied. |
| `exposure_ms` | Exposure, including the hardware-reported exposure when available. |
| `stage.x_um`, `stage.y_um`, `stage.z_um` | Measured stage coordinates associated with the image, where devices are available. |
| `camera_device`, `xy_stage_device`, `focus_device` | Device labels reported by Micro-Manager when available. |
| `channel.group`, `channel.name`, `channel.preset_index` | Actual channel group, active preset, and its index in the group's available presets. Captured even when a Change channel block is used without a channel loop. |
| `objective.group`, `objective.name`, `objective.preset_index` | Objective group's current preset and preset-list index, when an Objective configuration group exists. |
| `configuration_presets` | Every reported configuration group, its active preset, and its available preset names. |
| `device_properties` | All readable properties of loaded devices, including read-only properties. Values are Micro-Manager property strings; unavailable values are `null`. |
| `micro_manager_tags` | Original tagged-image metadata, including any camera-specific tags supplied by Micro-Manager. |
| `camera_pixel_type`, `color_space` | Original camera pixel format and grayscale/RGB classification when supplied by the camera acquisition path. |
| `pixel_size_um` | Active Micro-Manager pixel size, already corrected for binning and magnification; null if unavailable. |
| `micro_manager_pixel_size_affine` | Raw six-value MMCore affine vector in row-major order. |
| `micro_manager_pixel_size_config` | Active pixel-size configuration ID, when readable. |
| `pixel_to_stage` | Validated linear Micro-Manager affine coefficients, anchored at the acquisition stage position; null if unavailable or inconsistent. |
| `field_of_view_um` | Frame width and height in micrometers from the captured calibration. |
| `calibration_source`, `calibration_error` | Calibration provenance and any reason that stage conversion is unavailable. |
| `indices.frame_index` | Frame number within the experiment or acquisition series. |
| `indices.time_index` | Time-loop iteration, or series time point for series acquisitions. |
| `indices.position_index` | Position-loop iteration. |
| `indices.channel_index` | Channel-loop iteration; use `channel.preset_index` for the actual configuration's preset-list index. |
| `indices.z_index` | Z-loop iteration. |
| `indices.list_index` | Generic for-each list iteration, when used. |
| `experiment` | Original runtime loop context: applicable indices, position name, requested Z, actual XYZ, timestamp, elapsed time, run ID, and channel context. Existing context keys remain available for older analysis scripts. |
| `acquisition` | Capture block ID, requested exposure, save flag, position name, timestamps, elapsed run time, and actual channel/objective information. |
| `workflow.run_id`, `workflow.source` | Run identity and selected source. |
| `workflow.program` | Complete compiled workflow parameters, including counts, intervals, positions, presets, block IDs, Python code, and any other configured block parameters. |
| `workflow.globals` | Global variable values at capture time. |
| `workflow.positions_table` | Position-table snapshot at capture time. |
| `workflow.latest_python_result` | Most recent Python result before this acquisition, or `null`. |
| `workflow.working_directory` | Effective image-output folder at capture time. |
| `series` | Acquisition-series job ID, frame index, timestamp, elapsed time, and acquisition parameters when a series is used. |
| `shape`, `axes`, `image` | Array dimensions, axis notation (`YX` or `YXS`), width, height, and stored data type. RGB samples retain their scientific precision. |
| `file.filename`, `file.directory`, `file.saved_at_utc` | Actual saved filename, output directory, and save timestamp. |
| `hardware_snapshot_at_utc`, `hardware_snapshot_phase` | Hardware metadata collection time and whether it was collected during acquisition or when an already cached image was subsequently saved. |
| `metadata_read_errors` | Fields that could not be read, with their errors. One unavailable device property does not cause the acquired image to be lost. |

Readable hardware state is collected for captures that will be saved; unsaved live/navigation previews avoid that full property scan. Standard workflow and saved acquisition-series frames collect their hardware state as part of acquisition. Saving a cached image without an earlier full snapshot collects additional hardware information at save time and explicitly records that phase, rather than claiming it was captured earlier.

Values and applicable context vary by source and workflow. A configuration with no Objective group has no objective preset to report. Simulation has no physical Micro-Manager device properties. Device-read failures are documented instead of inventing values. Ordinary workflow captures include the complete run definition and current workflow state; standalone series captures use their series context.

The JSON is ASCII-safe with Unicode escaping, so names such as `ROI α` and units such as `µm` survive TIFF's description-string constraints. Non-finite numeric metadata are represented as `null`. Scientific image pixels are unchanged by metadata serialization.
