"""
Lets one router implementation serve either a fixed object (v1's global Storage) or one
resolved per request (v2's /layouts/{layout_id}/..., through LayoutManager).

Router factories take a value or a FastAPI dependency and wrap it with as_dependency(); their
routes then receive it via Depends(), so the same route code runs in both places.
"""
from typing import Callable, TypeVar, Union

T = TypeVar('T')
ValueOrDependency = Union[T, Callable[..., T]]


def as_dependency(source: ValueOrDependency) -> Callable[..., T]:
    """`source` itself when it's already a dependency (callable), else a dependency returning it."""
    if callable(source):
        return source
    return lambda: source
