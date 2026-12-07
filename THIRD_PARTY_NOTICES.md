# Bundled third-party code

## Blockly

The offline editor bundles Blockly browser assets in
`src/main/python/enderblocks/web/vendor/`. The upstream Apache-2.0 license is
included as `BLOCKLY-LICENSE`, and `VERSION` records the bundled version.
The source package and pinned dependency graph used for refreshing these assets
are in `blockly-runtime/package.json` and `blockly-runtime/package-lock.json`.

Source: https://github.com/google/blockly

## Appose Python

`src/main/python-vendor/appose/` contains Appose Python 0.12.0, distributed under
BSD-2-Clause. Its full license and upstream metadata are retained in
`src/main/python-vendor/appose-0.12.0.dist-info/`.

The worker has one local modification: response writes are serialized with a
lock to prevent callback and UI tasks from interleaving JSON protocol lines.
This patched copy takes precedence over the Appose package in the managed
Python environment and matches Fiji's Java Appose 0.12.0 API.

Source: https://github.com/apposed/appose-python

## Fiji macro example

The Find Maxima example and original batch-result protocol were based on
https://github.com/mutterer/pythonFijiReturn/tree/main/positions. The current
plugin uses in-memory input and reads a `results` JSON dictionary directly from
Fiji's interpreter through Appose.

## Runtime dependencies

ImageJ, Java Appose, and Groovy are Maven dependencies supplied by Fiji; their
classes are not shaded or copied into this JAR. Python dependencies are declared
in `src/main/payload/requirements.txt` and installed by Appose into its managed
environment. They retain their respective upstream licenses.
