"""Resolve station data paths within the checkout's data directory."""
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DATA_ROOT = ROOT / 'data'


class DataPathError(RuntimeError):
    pass


def data_path(path):
    candidate = DATA_ROOT / path
    try:
        relative = candidate.relative_to(DATA_ROOT)
    except ValueError:
        raise DataPathError(f'Data path must be inside {DATA_ROOT}: {path}') from None
    if any(part == '..' or ':' in part for part in relative.parts):
        raise DataPathError(f'Invalid data path: {path}')

    if DATA_ROOT.resolve() != DATA_ROOT:
        raise DataPathError(f'Data directory must be located at {DATA_ROOT}')
    resolved = candidate.resolve()
    if not resolved.is_relative_to(DATA_ROOT):
        raise DataPathError(f'Data path must resolve inside {DATA_ROOT}: {path}')
    return resolved


def input_path(path):
    """Accept absolute paths in data, or paths relative to data or the checkout."""
    path = Path(path)
    if path.parts and path.parts[0].lower() == 'data':
        path = Path(*path.parts[1:])
    return data_path(path)
