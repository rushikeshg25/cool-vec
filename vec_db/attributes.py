"""SQLite equality indexes for scalar fields of named collection metadata."""
import json
import re

PREFIX = "slate_attr_"


def _keys(field):
    # Only fixed, validated identifiers enter SQL. Values are always bound.
    if not isinstance(field, str) or not re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]{0,63}", field):
        raise ValueError("Use a simple metadata field name of at most 64 characters")
    return PREFIX + field.encode("ascii").hex(), f"json_extract(attrs, '$.{field}')"


def indexes(sql):
    """Read index definitions from the registry after open or compaction."""
    rows = sql.execute("SELECT name FROM sqlite_master WHERE type='index' "
                       "AND tbl_name='records' AND name GLOB ?", (PREFIX + "*",))
    return {bytes.fromhex(name[len(PREFIX):]).decode("ascii") for name, in rows}


def configure(sql, field, create):
    """SQLite backfills existing records and maintains the expression on writes."""
    name, expression = _keys(field)
    with sql:
        if create:
            sql.execute(f"CREATE INDEX IF NOT EXISTS {name} ON records ({expression}) "
                        "WHERE slot IS NOT NULL")
        else:
            sql.execute(f"DROP INDEX IF EXISTS {name}")


def select_candidates(fields, where):
    """Use scalar predicates to narrow the rows requiring full JSON comparison."""
    statement = "SELECT slot,attrs FROM records WHERE slot IS NOT NULL"
    params = []
    for field, value in where.items():
        if field not in fields or isinstance(value, (dict, list)):
            continue
        # SQLite JSON numbers outside the exact integer range can lose precision.
        if isinstance(value, (float, int)) and abs(value) >= 2**53:
            continue
        _, expression = _keys(field)
        # Parse both operands with SQLite. Binding a Python float directly can
        # lose an exact match when the two JSON decoders round differently.
        statement += f" AND {expression} IS json_extract(?, '$')"
        params.append(json.dumps(value, allow_nan=False))
    return statement, params
