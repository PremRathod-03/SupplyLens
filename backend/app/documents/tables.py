def table_text(table: dict) -> str:
    rows = [table.get("headers", [])] + table.get("rows", [])
    return "\n".join(" | ".join("" if value is None else str(value) for value in row) for row in rows)
