"""Versioned note deletion and deletion receipts for the two-way vault sync.

Only Markdown notes are moved. Attachments can be shared and remain intact.
Receipts travel between devices, applied markers do not. Modified replicas are
preserved as conflict notes instead of silently deleted or resurrected.

Notes moved or deleted outside Arvix (in Obsidian itself) leave no receipt, and the next
rsync used to bring the old path back — a duplicate after every move. Each replica keeps a
private manifest of what existed after the last sync; `detect` turns notes that vanished
since then into ordinary receipts, so the other side removes its copy instead of returning it.
"""
import json
import os
import uuid
from pathlib import Path

from arvix.vault import Vault, VaultConflict, VaultError, sha

RECEIPTS = '.arvix-deletions'
MANIFEST = RECEIPTS + '/applied/manifest.json'  # applied/ never leaves this replica
# More notes vanished at once than this — a broken mount or a half-copied vault, not a person
# deleting notes: stop the sync instead of spreading the loss to the other replica.
MASS_LOSS = 20


def private_dir(root, rel):
    path = root / rel
    if path.is_symlink() or not path.resolve().is_relative_to(root):
        raise VaultError('Служебная папка удаления не должна быть символической ссылкой')
    path.mkdir(parents=True, exist_ok=True)
    return path


def delete(vault, rel, base_sha):
    path = vault.resolve(rel, must_exist=True)
    if path.suffix.lower() != '.md':
        raise VaultError('Можно удалить только заметку Markdown')
    current = path.read_text(encoding='utf-8')
    if not base_sha or sha(current) != base_sha:
        raise VaultConflict(vault.rel(path), current)
    ident = uuid.uuid4().hex
    folder = private_dir(vault.root, RECEIPTS)
    applied = private_dir(vault.root, RECEIPTS + '/applied')
    trash = private_dir(vault.root, '.trash') / (ident + '.md')
    receipt = {'id': ident, 'path': vault.rel(path), 'sha': base_sha, 'trash': '.trash/' + trash.name}
    target = folder / (ident + '.json')
    target.write_text(json.dumps(receipt, ensure_ascii=False), encoding='utf-8')
    try:
        path.rename(trash)
    except OSError:
        target.unlink()
        raise
    (applied / ident).touch()
    return receipt


def move(vault, rel, folder, base_sha):
    src = vault.resolve(rel, must_exist=True)
    if src.suffix.lower() != '.md':
        raise VaultError('Можно перемещать только заметки Markdown')
    if folder.startswith('/') or any(p.startswith('.') for p in Path(folder).parts):
        raise VaultError('Выбери папку внутри хранилища')
    dest = vault.resolve(str(Path(folder) / src.name))
    text = src.read_text(encoding='utf-8')
    if not base_sha or sha(text) != base_sha:
        raise VaultConflict(rel, text)
    if dest == src:
        raise VaultError('Заметка уже в этой папке')
    # A hard link reserves the new name without overwriting an existing file.
    # Publish a receipt for the old name before it disappears on this replica.
    dest.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.link(src, dest)
    except FileExistsError as exc:
        raise VaultError('В выбранной папке уже есть заметка с таким именем') from exc
    ident = uuid.uuid4().hex
    receipt = {'id': ident, 'path': vault.rel(src), 'sha': base_sha, 'destination': vault.rel(dest)}
    try:
        folder_path = private_dir(vault.root, RECEIPTS)
        applied = private_dir(vault.root, RECEIPTS + '/applied')
        tmp = folder_path / (ident + '.tmp')
        target = folder_path / (ident + '.json')
        tmp.write_text(json.dumps(receipt, ensure_ascii=False), encoding='utf-8')
        tmp.replace(target)
        try:
            src.unlink()
        except OSError:
            target.unlink()
            raise
    except OSError:
        dest.unlink()
        raise
    except VaultError:
        dest.unlink()
        raise
    (applied / ident).touch()
    return receipt


def apply_receipts(root):
    vault = Vault(Path(root))
    folder = private_dir(vault.root, RECEIPTS)
    applied = private_dir(vault.root, RECEIPTS + '/applied')
    results = []
    for receipt in sorted(folder.glob('*.json')):
        ident = receipt.stem
        if len(ident) != 32 or any(c not in '0123456789abcdef' for c in ident):
            raise VaultError('Некорректный идентификатор удаления')
        if (applied / ident).exists():
            continue
        data = json.loads(receipt.read_text(encoding='utf-8'))
        path = vault.resolve(data['path'])
        if path.suffix.lower() != '.md':
            raise VaultError('Запись удаления не является заметкой')
        result = {'path': data['path'], 'conflict': False}
        if path.is_file():
            current = path.read_text(encoding='utf-8')
            if sha(current) == data['sha']:
                target = private_dir(vault.root, '.trash') / (ident + '.md')
            else:
                target = path.with_name(path.stem + ' (конфликт удаления ' + ident + ').md')
                result['conflict'] = True
            if target.exists():
                raise VaultError('Копия удаляемой заметки уже существует; проверь корзину')
            path.rename(target)
        (applied / ident).touch()
        results.append(result)
    return results


def snapshot(vault):
    """{path: sha} of every note in the replica, service folders excluded."""
    out = {}
    for path in vault.files():
        try:
            out[vault.rel(path)] = sha(path.read_bytes().decode('utf-8', errors='replace'))
        except OSError:
            continue
    return out


def remember(root):
    """After a successful sync: what this replica holds now is the base for the next `detect`."""
    vault = Vault(Path(root))
    private_dir(vault.root, RECEIPTS + '/applied')
    notes = snapshot(vault)
    target = vault.root / MANIFEST
    tmp = target.with_suffix('.tmp')
    tmp.write_text(json.dumps(notes, ensure_ascii=False), encoding='utf-8')
    tmp.replace(target)
    return len(notes)


def detect(root):
    """Notes present after the last sync and gone now were moved or deleted here by hand:
    write a receipt for each, as `move`/`delete` would have. No manifest yet — nothing to compare."""
    vault = Vault(Path(root))
    manifest = vault.root / MANIFEST
    if not manifest.is_file():
        return []
    before = json.loads(manifest.read_text(encoding='utf-8'))
    now = snapshot(vault)
    gone = sorted(set(before) - set(now))
    fresh = {path: digest for path, digest in now.items() if path not in before}
    lost = [rel for rel in gone if before[rel] not in fresh.values()]  # moved notes are not lost
    if len(lost) > max(MASS_LOSS, len(before) // 5):
        raise VaultError(f'Пропало {len(lost)} заметок из {len(before)} сразу — синхронизация остановлена, проверь хранилище')
    folder = private_dir(vault.root, RECEIPTS)
    applied = private_dir(vault.root, RECEIPTS + '/applied')
    pending = set()
    for receipt in folder.glob('*.json'):  # already covered by Arvix's own move/delete
        try:
            data = json.loads(receipt.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        pending.add((data.get('path'), data.get('sha')))
    receipts = []
    for rel in gone:
        if (rel, before[rel]) in pending:
            continue
        ident = uuid.uuid4().hex
        receipt = {'id': ident, 'path': rel, 'sha': before[rel], 'manual': True}
        moved = [path for path, digest in fresh.items() if digest == before[rel]]
        if moved:
            receipt['destination'] = min(moved, key=lambda p: (Path(p).name != Path(rel).name, p))
        tmp = folder / (ident + '.tmp')
        tmp.write_text(json.dumps(receipt, ensure_ascii=False), encoding='utf-8')
        tmp.replace(folder / (ident + '.json'))
        (applied / ident).touch()
        receipts.append(receipt)
    return receipts


if __name__ == '__main__':
    import sys
    command = sys.argv[2] if len(sys.argv) > 2 else 'apply'
    if command == 'detect':
        print(json.dumps({'detected': len(detect(sys.argv[1]))}))
    elif command == 'remember':
        print(json.dumps({'remembered': remember(sys.argv[1])}))
    else:
        result = apply_receipts(sys.argv[1])
        print(json.dumps({'applied': len(result), 'conflicts': sum(r['conflict'] for r in result)}))
