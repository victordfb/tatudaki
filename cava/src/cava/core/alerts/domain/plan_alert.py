def plan_ready_title(list_name: str) -> str:
    return f"New plan ready: {list_name}"


def plan_version_title(list_name: str, version: int) -> str:
    return f"New plan version: {list_name} (v{version})"


def deadline_not_met_title(list_name: str) -> str:
    return f"Deadline not met: {list_name}"


def plan_incomplete_title(list_name: str) -> str:
    return f"Plan incomplete: {list_name}"


def plan_version_subject(shopping_list_id: str, version: int) -> str:
    """Each version is its own alert: a plain list id would suppress later versions while the first stays open."""
    return f"{shopping_list_id}/v{version}"
