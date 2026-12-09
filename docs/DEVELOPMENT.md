# Development

## Layout

| Path | Purpose |
| --- | --- |
| `pom.xml` | SciJava-managed Java build and single-JAR packaging |
| `src/main/java/org/blocks4mic/` | Fiji plugin, environment bootstrap, macro and image bridge |
| `src/main/resources/plugins.config` | Fiji menu registration |
| `src/main/python/` | Appose worker, Qt/Blockly interface, microscope and workflow runtime |
| `src/main/python-vendor/` | Appose Python 0.12.0 with serialized protocol writes |
| `src/main/payload/` | Managed environment name and Python requirements |
| `src/test/java/` | Payload packaging test and opt-in Fiji host integration harness |
| `tests/` | Python workflow, camera, metadata, preview, and memory tests |
| `blockly-runtime/` | npm manifests for refreshing offline Blockly assets |
| `tools/` | Asset refresh, integration checks, and explicit deployment |

Fiji is the only application entry point. Generated artifacts, environments,
deployment backups, and workflow data are excluded from source control.

## SciJava dependencies

The build follows the [FigSpace POM](https://github.com/mutterer/FigSpace/blob/HEAD/pom.xml):
SciJava parent **45.1.0**, Java **11**, and Appose **0.12.0**. Direct production
dependencies are `net.imagej:ij`, `org.apposed:appose:0.12.0`, and
`org.apache.groovy:groovy-json`. ImageJ and Groovy versions come from SciJava.
JUnit and `ij1-patcher` are test dependencies only.

Fiji supplies these Java libraries. Their classes are not shaded into the plugin.
There are no `systemPath` dependencies or local Fiji JARs in the Maven compile
path. SciJava's duplicate-class, bytecode, plugin-version, and reproducibility
checks remain enabled. Its metadata rule requires the fields actually used by
this project; no fictitious contributor roster or mailing list is declared.

```sh
mvn verify
mvn dependency:tree -DoutputFile=target/dependency-tree.txt
```

POM repository URLs are prepared for `mutterer/blocks4mic`; review them before
publishing if a different name is selected. Building never configures a remote,
pushes code, publishes Maven artifacts, or installs files into Fiji.

## Runtime and memory

Maven embeds Python source, vendored Appose, environment requirements, and
license files as `blocks4mic-payload.zip`. Building needs no Python interpreter.
The plugin extracts into a SHA-256 directory under
`${XDG_CACHE_HOME:-~/.cache}/blocks4mic-appose/`, using a file lock and atomic move.

Appose's uv builder creates the Python 3.12 environment named in
`src/main/payload/environment.properties`, currently `blocks4mic-fiji-20261123-jar1`.
On Linux it lives under `~/.local/share/appose/`. Requirements are embedded from
`src/main/payload/requirements.txt`. Change the name and rebuild, or set Java
property `-Dblocks4mic.env.name=another-name`, to test a fresh environment.
The deployed worker never uses the checkout's development virtualenv.

The host reads the Micro-Manager launch script from ImageJ preference
`blocks4mic.micromanager.launcher` and passes it to the UI worker at startup.
Launch failures offer a Qt file chooser on the main thread. The worker reports a
successful script only when the ZMQ bridge responds; the host then updates the
preference and calls `Prefs.savePreferences()`. Merely starting a process, a
cancelled chooser, or a failed launch does not overwrite that preference.

Python owns shared-memory allocations. Java attaches with Appose, copies pixels
into ImageJ arrays, and acknowledges completion before Python releases memory.
uint8, uint16 and float32 retain their values; masks become uint8 0/1 and other
numeric types become ImageJ float32. RGB8 is packed RGB; RGB16/float use three
composite channels. Metadata are JSON in ImageJ's Info property. The current Micro-Manager pixel
size and affine transform are captured with each frame. Valid scalar size also
sets Fiji's native spatial calibration; affine coefficients remain in Info.
Stage mapping uses MMCore's row-major linear coefficients, with translation
anchored at the acquisition position. An affine scale differing from the active
pixel size by more than 10% is rejected, matching Micro-Manager's navigation
sanity check. The removed workflow calibration block cannot override hardware
calibration; older serialized blocks are stripped before Blockly loading.

Fiji requests execute serially. Stop and timeout cancel this plugin's interpreter.
Native plugins can delay cancellation; memory and the experiment reservation
remain alive until acknowledgement. Finish any manual macro before using a Fiji
block. The default processing path stays hidden; only explicit display opens an
image window, unless custom macro code requests otherwise.

## Tests and assets

`mvn verify` runs SciJava checks and the payload packaging test. Python tests use
`requirements-dev.txt`; GitHub CI runs them with Python 3.12. Set `FIJI_HOME` for
the optional ImageJ TIFF metadata check.

```sh
python tools/integration_test.py --fiji /path/to/Fiji
python tools/integration_test.py --fiji /path/to/Fiji --gui
```

Only these opt-in checks use the local Fiji classpath to provide a real test host.
The backend checks shared-memory types, endian/strided inputs, host identity,
custom results, timeout and recovery. The GUI test loads Blockly, round-trips a
workflow, executes acquisition and hidden processing, reads the result getter,
and displays one image. It verifies that processing opened no windows and that
displayed pixels survive memory release. Hardware testing is separate.

To refresh the licensed offline Blockly assets:

```sh
cd blockly-runtime
npm ci
cd ..
python tools/vendor_blockly.py
mvn verify
```

Node.js is only needed for this refresh, not for normal builds or use.

## Explicit local deployment

```sh
python tools/deploy.py /path/to/Fiji/plugins
```

The script backs up an existing JAR and recognized legacy payload folder under
the user cache, deploys `target/Blocks4Mic_Appose.jar`, and removes only that legacy
folder. Other plugins are untouched. Restart Fiji after upgrading loaded Java
classes. Removing the JAR does not remove its environment or saved workflows.

## Shared block store

`enderblocks/store.py` reads the public `mutterer/blocks4mic-store` main branch, resolves it to a commit, and derives categories from JSON file paths. Each entry has schema version 1, ID/title/author/description/version, and a single serialized Blockly `block`. A dedicated Bridge executor fetches the catalogue away from the Qt thread and reports results through the normal queued event channel. Import uses Blockly serialization, retains entry provenance in block data, and never runs downloaded code. `tests/test_store.py` covers schema errors, revision pinning, asynchronous delivery, and the actual Qt/Blockly dialog; the GUI check uses a local fixture catalogue and no hardware or network.
