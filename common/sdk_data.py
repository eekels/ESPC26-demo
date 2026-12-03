"""Convert SDK model objects before passing data to standalone graders."""


def plain_data(obj):
    """Convert SDK objects (pydantic / Azure models) into plain dicts and lists."""
    if obj is None or isinstance(obj, (str, int, float, bool)):
        return obj
    if isinstance(obj, dict):
        return {key: plain_data(value) for key, value in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [plain_data(value) for value in obj]
    for method in ("model_dump", "as_dict", "to_dict"):
        convert = getattr(obj, method, None)
        if callable(convert):
            return plain_data(convert())
    if hasattr(obj, "__dict__"):
        return {k: plain_data(v) for k, v in vars(obj).items() if not k.startswith("_")}
    return str(obj)
