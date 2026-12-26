import json

from app.services.search_service import inspect_index_schema


def main() -> int:
    result = inspect_index_schema()
    print(json.dumps(result, indent=2))
    return 0 if result["valid"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
