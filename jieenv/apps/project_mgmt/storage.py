import hashlib
import json
import logging
import os
import uuid
from datetime import datetime

from jiecore.json_storage import JsonStore
from .config import PROJECTS_FILE, TRASH_FILE, LAST_CURSOR_FILE, SETTINGS_FILE

logger = logging.getLogger(__name__)


def _ws_id_for_path(path: str) -> str:
    normalized = os.path.abspath(path).replace('\\', '/').lower()
    return 'ws_' + hashlib.md5(normalized.encode('utf-8')).hexdigest()[:12]


def _default_settings() -> dict:
    from apps.mainapp.config import WORKSPACE_ROOT
    ws_path = str(WORKSPACE_ROOT)
    ws_id = _ws_id_for_path(ws_path)
    return {
        'workspaces': [
            {
                'id': ws_id,
                'name': 'JieEnv内工作区',
                'path': ws_path,
                'is_default': True,
            }
        ],
        'last_used_id': ws_id,
    }


def get_settings() -> dict:
    if not SETTINGS_FILE.exists():
        default = _default_settings()
        save_settings(default)
        return default
    try:
        with open(SETTINGS_FILE, 'r', encoding='utf-8') as f:
            data = json.load(f)
        if not isinstance(data, dict) or 'workspaces' not in data:
            default = _default_settings()
            save_settings(default)
            return default
        if 'last_used_id' not in data:
            data['last_used_id'] = ''
        return data
    except Exception as e:
        logger.warning('get_settings failed: %s, returning default', e)
        return _default_settings()


def save_settings(data: dict) -> None:
    try:
        with open(SETTINGS_FILE, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    except Exception as e:
        logger.warning('save_settings failed: %s', e)


def list_workspaces() -> list:
    return get_settings().get('workspaces', [])


def get_default_workspace() -> dict | None:
    for ws in list_workspaces():
        if ws.get('is_default'):
            return ws
    wss = list_workspaces()
    return wss[0] if wss else None


def get_workspace(ws_id: str) -> dict | None:
    for ws in list_workspaces():
        if ws.get('id') == ws_id:
            return ws
    return None


def add_workspace(name: str, path: str) -> dict | None:
    if not name or not path:
        return None
    path = os.path.abspath(path)
    data = get_settings()
    for ws in data['workspaces']:
        if os.path.abspath(ws.get('path', '')) == path:
            return None
    ws_id = _ws_id_for_path(path)
    new_ws = {
        'id': ws_id,
        'name': name.strip(),
        'path': path,
        'is_default': len(data['workspaces']) == 0,
    }
    data['workspaces'].append(new_ws)
    save_settings(data)
    return new_ws


def remove_workspace(ws_id: str) -> str:
    data = get_settings()
    wss = data.get('workspaces', [])
    if len(wss) <= 1:
        return 'at_least_one'
    target = next((ws for ws in wss if ws.get('id') == ws_id), None)
    if not target:
        return 'not_found'
    if target.get('is_default'):
        return 'default_not_removable'
    data['workspaces'] = [ws for ws in wss if ws.get('id') != ws_id]
    if data.get('last_used_id') == ws_id:
        data['last_used_id'] = data['workspaces'][0]['id'] if data['workspaces'] else ''
    save_settings(data)
    return ''


def update_workspace(ws_id: str, name: str | None = None, path: str | None = None) -> dict | None:
    data = get_settings()
    for ws in data['workspaces']:
        if ws.get('id') == ws_id:
            if name is not None and name.strip():
                ws['name'] = name.strip()
            if path is not None and path.strip():
                ws['path'] = os.path.abspath(path.strip())
            save_settings(data)
            return ws
    return None


def set_default_workspace(ws_id: str) -> bool:
    data = get_settings()
    found = False
    for ws in data['workspaces']:
        if ws.get('id') == ws_id:
            ws['is_default'] = True
            found = True
        else:
            ws['is_default'] = False
    if not found:
        return False
    data['last_used_id'] = ws_id
    save_settings(data)
    return True


def get_last_used_workspace() -> dict | None:
    data = get_settings()
    last_id = data.get('last_used_id', '')
    if last_id:
        ws = get_workspace(last_id)
        if ws:
            return ws
    return get_default_workspace()

logger = logging.getLogger(__name__)

_store = JsonStore(PROJECTS_FILE, default=[])
_trash_store = JsonStore(TRASH_FILE, default=[])

_health_cache_dirty = True


def invalidate_health_cache():
    global _health_cache_dirty
    _health_cache_dirty = True


def _touch_health():
    global _health_cache_dirty
    _health_cache_dirty = False


def list_projects() -> list:
    return _store.all()


def get_project(project_id: str) -> dict | None:
    return _store.get(project_id)


def add_project(record: dict) -> dict:
    record = dict(record)
    record.setdefault('id', uuid.uuid4().hex[:12])
    record.setdefault('name', '')
    record.setdefault('template_id', 'empty')
    record.setdefault('project_dir', '')
    record.setdefault('status', 'active')
    record.setdefault('bindings', [])
    record.setdefault('created_at', datetime.now().strftime('%Y-%m-%d %H:%M:%S'))
    record.setdefault('last_event_cursor', 0)
    result = _store.add(record)
    invalidate_health_cache()
    return result


def list_ready_projects() -> list:
    return _store.all()


def update_project(project_id: str, **fields) -> dict | None:
    result = _store.update(project_id, **fields)
    invalidate_health_cache()
    return result


def remove_project(project_id: str) -> bool:
    result = _store.remove(project_id)
    invalidate_health_cache()
    return result


def move_to_trash(project_id: str) -> bool:
    project = _store.get(project_id)
    if not project:
        return False
    record = dict(project)
    record['deleted_at'] = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    _trash_store.add(record)
    _store.remove(project_id)
    invalidate_health_cache()
    return True


def list_trash() -> list:
    return list(_trash_store.all())


def restore_from_trash(project_id: str) -> bool:
    project = _trash_store.get(project_id)
    if not project:
        return False
    record = dict(project)
    record.pop('deleted_at', None)
    _store.add(record)
    _trash_store.remove(project_id)
    invalidate_health_cache()
    return True


def delete_permanent(project_id: str) -> bool:
    return _trash_store.remove(project_id)


def read_last_cursor() -> int:
    try:
        with open(LAST_CURSOR_FILE, 'r', encoding='utf-8') as f:
            data = json.load(f)
            return int(data.get('cursor', 0))
    except Exception:
        return 0


def write_last_cursor(cursor: int) -> None:
    try:
        with open(LAST_CURSOR_FILE, 'w', encoding='utf-8') as f:
            json.dump({'cursor': cursor}, f, ensure_ascii=False, indent=2)
    except Exception as e:
        logger.warning('write_last_cursor failed: %s', e)


def apply_events(events: list) -> None:
    if not events:
        return
    logger.info('project_mgmt 启动补漏: 消费 %d 条事件', len(events))