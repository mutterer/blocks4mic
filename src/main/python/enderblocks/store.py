"""Read self-contained Blockly blocks from the public Blocks4Mic store."""
from copy import deepcopy
import json
from pathlib import PurePosixPath
from urllib.parse import quote
from urllib.request import Request, urlopen

REPOSITORY = 'mutterer/blocks4mic-store'
MAX_DOCUMENT_BYTES = 500_000


def read_json(url):
    request = Request(url, headers={'User-Agent':'Blocks4Mic-store', 'Accept':'application/vnd.github+json'})
    with urlopen(request, timeout=15) as response:
        data = response.read(MAX_DOCUMENT_BYTES + 1)
    if len(data) > MAX_DOCUMENT_BYTES:
        raise ValueError('Store document is too large')
    return json.loads(data)


def validate_entry(document, path):
    if not isinstance(document, dict) or document.get('schema_version') != 1:
        raise ValueError('Expected store schema_version 1')
    for key in ('id', 'title', 'author', 'description', 'version'):
        if not isinstance(document.get(key), str) or not document[key].strip():
            raise ValueError(f'Missing block {key}')
    block = document.get('block')
    if not isinstance(block, dict) or not isinstance(block.get('type'), str):
        raise ValueError('Missing serialized Blockly block')
    if 'next' in block:
        raise ValueError('A store entry must contain one block, not a workflow')
    if block['type'] in ('python_processing', 'fiji_processing'):
        code = block.get('extraState', {}).get('code')
        if not isinstance(code, str) or not code.strip() or len(code) > 100_000:
            raise ValueError('Processing block needs nonempty code up to 100 KB')
    result = deepcopy(document)
    result['path'] = path
    result['category'] = str(PurePosixPath(path).parent) if '/' in path else 'uncategorized'
    result['repository'] = REPOSITORY
    return result


def list_blocks(fetch=read_json):
    # Resolve main once so the listing and downloads describe the same revision.
    commit = fetch(f'https://api.github.com/repos/{REPOSITORY}/commits/main')['sha']
    tree = fetch(f'https://api.github.com/repos/{REPOSITORY}/git/trees/{commit}?recursive=1')
    if tree.get('truncated'):
        raise ValueError('Store listing was truncated; please try again after the store is reorganized')
    paths = sorted(item['path'] for item in tree.get('tree', [])
                   if item.get('type') == 'blob' and item.get('path', '').endswith('.json'))
    if len(paths) > 100:
        raise ValueError('Store contains more than 100 block entries')
    blocks, errors, ids = [], [], set()
    for path in paths:
        try:
            entry = validate_entry(fetch(f'https://raw.githubusercontent.com/{REPOSITORY}/{commit}/{quote(path, safe="/")}'), path)
            if entry['id'] in ids:
                raise ValueError('Duplicate block id')
            ids.add(entry['id'])
            blocks.append(entry)
        except Exception as error:
            errors.append(f'{path}: {error}')
    return {'blocks': blocks, 'errors': errors, 'repository':REPOSITORY, 'revision':commit}
