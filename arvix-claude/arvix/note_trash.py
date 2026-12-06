"""Versioned note deletion and deletion receipts for the two-way vault sync.

Only Markdown notes are moved. Attachments can be shared and remain intact.
Receipts travel between devices, applied markers do not. Modified replicas are
preserved as conflict notes instead of silently deleted or resurrected.
"""
import json
import os
import uuid
from pathlib import Path

from arvix.vault import Vault, VaultConflict, VaultError, sha

RECEIPTS = '.arvix-deletions'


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


if __name__ == '__main__':
    import sys
    result = apply_receipts(sys.argv[1])
    print(json.dumps({'applied': len(result), 'conflicts': sum(r['conflict'] for r in result)}))
