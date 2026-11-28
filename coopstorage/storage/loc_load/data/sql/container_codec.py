"""
Container <-> JSON-column conversion for SqlContainerDataStore.

Explicit field-by-field encoding, not pickle, so renaming or moving a class can't make
saved rows unreadable. Nested ids keep their type (a UUID comes back as a UUID), because
Resource and UnitOfMeasure compare by id and qualifier lists match on that equality.
The container's own id is stored as text: location slots hold container ids as strings
once saved, so a reloaded container's id is a str.
"""
import uuid
from typing import Any, Dict, Optional

from cooptools.qualifiers import WhiteBlackListQualifier

import coopstorage.storage.loc_load.dcs as dcs

_UUID_KEY = '$uuid'


def _id_out(value):
    return {_UUID_KEY: str(value)} if isinstance(value, uuid.UUID) else value


def _id_in(value):
    return uuid.UUID(value[_UUID_KEY]) if isinstance(value, dict) and _UUID_KEY in value else value


def _uom_out(uom: dcs.UnitOfMeasure) -> Dict:
    return {'id': _id_out(uom.id), 'name': uom.name, 'dimensions': list(uom.dimensions), 'details': uom.details}


def _uom_in(d: Dict) -> dcs.UnitOfMeasure:
    return dcs.UnitOfMeasure(id=_id_in(d['id']), name=d['name'], dimensions=tuple(d['dimensions']),
                             details=d.get('details') or {})


def _resource_out(resource: dcs.Resource) -> Dict:
    return {'id': _id_out(resource.id), 'name': resource.name, 'description': resource.description,
            'details': resource.details}


def _resource_in(d: Dict) -> dcs.Resource:
    return dcs.Resource(id=_id_in(d['id']), name=d['name'], description=d.get('description'),
                        details=d.get('details') or {})


def _qualifier_out(qualifier: Optional[WhiteBlackListQualifier], item_out) -> Optional[Dict]:
    """List items are Resources/UoMs (dicts) or plain values (e.g. names), kept as-is."""
    if qualifier is None:
        return None

    def items(values):
        if values is None:
            return None
        return [item_out(v) if isinstance(v, (dcs.Resource, dcs.UnitOfMeasure)) else v for v in values]

    return {'white_list': items(qualifier.white_list), 'black_list': items(qualifier.black_list)}


def _qualifier_in(d: Optional[Dict], item_in) -> Optional[WhiteBlackListQualifier]:
    if d is None:
        return None

    def items(values):
        if values is None:
            return None
        return [item_in(v) if isinstance(v, dict) else v for v in values]

    return WhiteBlackListQualifier(white_list=items(d.get('white_list')), black_list=items(d.get('black_list')))


def container_to_row(container: dcs.Container, layout_id: uuid.UUID) -> Dict[str, Any]:
    return {
        'id': str(container.id),
        'layout_id': layout_id,
        'uom': _uom_out(container.uom),
        'weight': container.weight,
        'contents': [
            {'id': _id_out(c.id), 'resource': _resource_out(c.resource), 'uom': _uom_out(c.uom), 'qty': c.qty,
             'details': c.details}
            for c in container.contents
        ],
        'uom_capacities': [
            {'uom': _uom_out(c.uom), 'capacity': c.capacity, 'details': c.details}
            for c in container.uom_capacities
        ],
        'resource_qualifier': _qualifier_out(container.resource_qualifier, _resource_out),
        'uom_qualifier': _qualifier_out(container.uom_qualifier, _uom_out),
        'details': container.details,
    }


def row_to_container(row) -> dcs.Container:
    return dcs.Container(
        id=row.id,
        uom=_uom_in(row.uom),
        weight=row.weight,
        contents=frozenset(
            dcs.ContainerContent(id=_id_in(c['id']), resource=_resource_in(c['resource']), uom=_uom_in(c['uom']),
                                 qty=c['qty'], details=c.get('details') or {})
            for c in row.contents or []
        ),
        uom_capacities=frozenset(
            dcs.UoMCapacity(uom=_uom_in(c['uom']), capacity=c['capacity'], details=c.get('details') or {})
            for c in row.uom_capacities or []
        ),
        resource_qualifier=_qualifier_in(row.resource_qualifier, _resource_in),
        uom_qualifier=_qualifier_in(row.uom_qualifier, _uom_in),
        details=row.details or {},
    )
