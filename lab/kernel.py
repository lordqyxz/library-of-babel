from contextvars import ContextVar, copy_context
from contextlib import contextmanager

_state = ContextVar('kernel_state', default=None)


def current_kernel():
    state = _state.get()
    return state['kernel'] if state else 'native'


@contextmanager
def execution(kernel):
    state = {'kernel': kernel, 'calls': 0}
    token = _state.set(state)
    try:
        yield state
    finally:
        _state.reset(token)


@contextmanager
def direct_model_calls():
    """An enclosing agent loop already owns SDK orchestration. Count its model calls once."""
    parent = _state.get()
    with execution('native') as nested:
        try:
            yield
        finally:
            if parent is not None:
                parent['calls'] += nested['calls']


def pi_available():
    try:
        from . import pi_bridge

        return bool(pi_bridge.available())
    except (ImportError, AttributeError):
        return False


def dsh_available():
    try:
        from . import dsh_bridge

        return bool(dsh_bridge.available())
    except (ImportError, AttributeError):
        return False


def complete(system, user, invoke):
    state = _state.get()
    context = copy_context()

    def counted(system, user):
        if state is not None:
            state['calls'] += 1
        return context.copy().run(invoke, system, user)

    if current_kernel() == 'pi':
        if not pi_available():
            raise ValueError('Pi 内核不可用，请检查依赖。')
        from . import pi_bridge

        return pi_bridge.complete(system, user, counted)
    if current_kernel() == 'dsh':
        if not dsh_available():
            raise ValueError('DSH 内核不可用，请检查依赖。')
        from . import dsh_bridge

        return dsh_bridge.complete(system, user, counted)
    return counted(system, user)


def deep_python():
    import os
    from pathlib import Path
    root = Path(__file__).resolve().parents[1] / 'deep-runtime'
    return root / '.venv' / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')


def deep_available():
    return deep_python().is_file() and (deep_python().parents[2] / 'loop.py').is_file()


def record_request():
    state = _state.get()
    if state is not None:
        state['calls'] += 1
